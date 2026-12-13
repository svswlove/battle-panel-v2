# ==============================================================================
# tools/make_icon.ps1 — 作战面板 v2「曜石流光 · Obsidian Pulse」多尺寸图标生成器
# ------------------------------------------------------------------------------
# 职责：
#   基于 Obsidian Glass（琉璃暗夜，app/web/themes.css）旗舰配色，使用 .NET
#   System.Drawing.Drawing2D 在 1024×1024 超采样画布上精绘方案 A「曜石流光」
#   图标（Apple/Linear 连续曲率超椭圆方圆底 + 顶部冰蓝玻璃高光描边 + 外层暗色发丝
#   + 丝滑扬升冰蓝脉动曲线 + 极光余晖 + 顶点四芒星点），对 16×16 / 24×24 小尺寸
#   做光学加粗与简化优化，并以两阶段 HighQualityBicubic 下采样打包为 32bpp DIB 帧 ICO。
#
# 上下游：
#   - 上游配色基准：app/web/themes.css（#0f1218 / #161a23 / #8ab4f8 / #46c97e / #fdd663 / #ff6b66）
#   - 下游产物：
#       1) app\web\panel-v2.ico                (7 帧 DIB: 16/24/32/48/64/128/256，网页 favicon)
#       2) shell\PanelShell\Assets\panel-v2.ico (7 帧 DIB，同步)
#       3) desktop\assets\icon_app.ico         (7 帧 DIB，Go 桌面管家 PE 图标与 WebView2 窗口图标)
#       4) desktop\assets\tray_running.ico     (4 帧 DIB: 16/24/32/48，运行中翡翠点 #46c97e)
#       5) desktop\assets\tray_updating.ico    (4 帧 DIB: 16/24/32/48，热更/日更流金点 #fdd663)
#       6) desktop\assets\tray_sleeping.ico    (4 帧 DIB: 16/24/32/48，闲时休眠冰蓝点 #8ab4f8)
#       7) desktop\assets\tray_error.ico       (4 帧 DIB: 16/24/32/48，异常告警珊瑚红点 #ff6b66)
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\make_icon.ps1
#   可选：-PreviewDir <目录> 仅在显式指定时输出 PNG 预览图，默认不写任何临时预览目录。
# ==============================================================================

param(
    [string]$Out = (Join-Path $PSScriptRoot '..\app\web\panel-v2.ico'),
    [string]$PreviewDir = '',
    [switch]$SkipProgramData
)

$ErrorActionPreference = 'Stop'

Add-Type -AssemblyName System.Drawing
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;

public enum PulseTrayBadge { None, Running, Updating, Sleeping, Error }

public static class PanelIconV2
{
    static readonly Color ColBg         = Color.FromArgb(255, 0x0f, 0x12, 0x18);
    static readonly Color ColAccent     = Color.FromArgb(255, 0x8a, 0xb4, 0xf8);
    static readonly Color ColAccentDeep = Color.FromArgb(255, 0x5b, 0x8d, 0xef);
    static readonly Color ColDown       = Color.FromArgb(255, 0x46, 0xc9, 0x7e);
    static readonly Color ColWarn       = Color.FromArgb(255, 0xfd, 0xd6, 0x63);
    static readonly Color ColUp         = Color.FromArgb(255, 0xff, 0x6b, 0x66);

    static GraphicsPath CreateSquircle(float cx, float cy, float rx, float ry, double n, int steps)
    {
        PointF[] pts = new PointF[steps];
        for (int i = 0; i < steps; i++)
        {
            double t = 2.0 * Math.PI * i / steps;
            double ct = Math.Cos(t);
            double st = Math.Sin(t);
            double x = Math.Sign(ct) * Math.Pow(Math.Abs(ct), 2.0 / n) * rx + cx;
            double y = Math.Sign(st) * Math.Pow(Math.Abs(st), 2.0 / n) * ry + cy;
            pts[i] = new PointF((float)x, (float)y);
        }
        GraphicsPath p = new GraphicsPath();
        p.AddPolygon(pts);
        p.CloseFigure();
        return p;
    }

    static void FillRadialGlow(Graphics g, float cx, float cy, float rx, float ry, Color centerCol, Color midCol, float midPos)
    {
        using (GraphicsPath gp = new GraphicsPath())
        {
            gp.AddEllipse(cx - rx, cy - ry, rx * 2f, ry * 2f);
            using (PathGradientBrush pgb = new PathGradientBrush(gp))
            {
                pgb.CenterPoint = new PointF(cx, cy);
                ColorBlend cb = new ColorBlend(3);
                cb.Positions = new float[] { 0f, 1f - midPos, 1f };
                cb.Colors = new Color[] { Color.FromArgb(0, midCol), midCol, centerCol };
                pgb.InterpolationColors = cb;
                g.FillPath(pgb, gp);
            }
        }
    }

    static void DrawObsidianBase(Graphics g, bool smallOpt)
    {
        float margin = smallOpt ? 22f : 38f;
        float half = 512f - margin;
        using (GraphicsPath sq = CreateSquircle(512f, 512f, half, half, 4.4, 256))
        {
            RectangleF bounds = new RectangleF(512f - half, 512f - half, half * 2f, half * 2f);
            using (LinearGradientBrush bg = new LinearGradientBrush(
                new PointF(bounds.Left, bounds.Top),
                new PointF(bounds.Right, bounds.Bottom),
                Color.Black, Color.Black))
            {
                ColorBlend cb = new ColorBlend(4);
                cb.Positions = new float[] { 0f, 0.34f, 0.74f, 1f };
                cb.Colors = new Color[] {
                    Color.FromArgb(255, 0x26, 0x2e, 0x41),
                    Color.FromArgb(255, 0x17, 0x1c, 0x27),
                    Color.FromArgb(255, 0x0f, 0x12, 0x19),
                    Color.FromArgb(255, 0x0a, 0x0d, 0x13)
                };
                bg.InterpolationColors = cb;
                g.FillPath(bg, sq);
            }

            Region oldClip = g.Clip;
            g.SetClip(sq, CombineMode.Intersect);

            FillRadialGlow(g, 512f, 150f, 640f, 440f,
                Color.FromArgb(smallOpt ? 78 : 66, ColAccent),
                Color.FromArgb(20, ColAccent), 0.55f);

            FillRadialGlow(g, 820f, 860f, 420f, 360f,
                Color.FromArgb(30, 0x5b, 0x8d, 0xef),
                Color.FromArgb(8, 0x5b, 0x8d, 0xef), 0.50f);

            if (!smallOpt)
            {
                using (GraphicsPath topSheen = new GraphicsPath())
                {
                    topSheen.AddEllipse(80f, -210f, 864f, 430f);
                    using (LinearGradientBrush sb = new LinearGradientBrush(
                        new PointF(512f, 30f), new PointF(512f, 230f),
                        Color.FromArgb(28, 0xe8, 0xf2, 0xff),
                        Color.FromArgb(0, 0xe8, 0xf2, 0xff)))
                    {
                        sb.WrapMode = WrapMode.TileFlipXY;
                        ColorBlend scb = new ColorBlend(3);
                        scb.Positions = new float[] { 0f, 0.55f, 1f };
                        scb.Colors = new Color[] {
                            Color.FromArgb(26, 0xe8, 0xf2, 0xff),
                            Color.FromArgb(8,  0x8a, 0xb4, 0xf8),
                            Color.FromArgb(0,  0x8a, 0xb4, 0xf8)
                        };
                        sb.InterpolationColors = scb;
                        g.FillPath(sb, topSheen);
                    }
                }
            }

            g.Clip = oldClip;

            // 外层暗色发丝（浅色任务栏防虚边）
            float outerW = smallOpt ? 22f : 10f;
            using (Pen outerDark = new Pen(Color.FromArgb(smallOpt ? 140 : 185, 0x06, 0x08, 0x0c), outerW))
            {
                outerDark.LineJoin = LineJoin.Round;
                g.DrawPath(outerDark, sq);
            }

            // 内层冰蓝玻璃高光描边（深色任务栏防融边）
            float rimInset = smallOpt ? 18f : 7f;
            using (GraphicsPath sqInner = CreateSquircle(512f, 512f, half - rimInset, half - rimInset, 4.4, 256))
            using (LinearGradientBrush rimBrush = new LinearGradientBrush(
                new PointF(512f - half, 512f - half),
                new PointF(512f + half, 512f + half),
                Color.White, Color.White))
            {
                ColorBlend rcb = new ColorBlend(4);
                rcb.Positions = new float[] { 0f, 0.30f, 0.68f, 1f };
                if (smallOpt)
                {
                    rcb.Colors = new Color[] {
                        Color.FromArgb(200, 0xc8, 0xde, 0xff),
                        Color.FromArgb(120, 0x8a, 0xb4, 0xf8),
                        Color.FromArgb(75,  0x6b, 0x93, 0xd6),
                        Color.FromArgb(105, 0x8a, 0xb4, 0xf8)
                    };
                }
                else
                {
                    rcb.Colors = new Color[] {
                        Color.FromArgb(165, 0xd6, 0xe6, 0xff),
                        Color.FromArgb(78,  0x8a, 0xb4, 0xf8),
                        Color.FromArgb(38,  0x5b, 0x8d, 0xef),
                        Color.FromArgb(65,  0x8a, 0xb4, 0xf8)
                    };
                }
                rimBrush.InterpolationColors = rcb;
                using (Pen rimPen = new Pen(rimBrush, smallOpt ? 34f : 11f))
                {
                    rimPen.LineJoin = LineJoin.Round;
                    g.DrawPath(rimPen, sqInner);
                }
            }
        }
    }

    static void DrawObsidianPulse(Graphics g, bool smallOpt)
    {
        DrawObsidianBase(g, smallOpt);

        float margin = smallOpt ? 22f : 38f;
        float half = 512f - margin;
        using (GraphicsPath sq = CreateSquircle(512f, 512f, half - 10f, half - 10f, 4.4, 256))
        {
            Region oldClip = g.Clip;
            g.SetClip(sq, CombineMode.Intersect);

            if (!smallOpt)
            {
                using (Pen gridPen = new Pen(Color.FromArgb(15, 0x8a, 0xb4, 0xf8), 2.5f))
                {
                    g.DrawLine(gridPen, 120f, 360f, 904f, 360f);
                    g.DrawLine(gridPen, 120f, 540f, 904f, 540f);
                    g.DrawLine(gridPen, 120f, 720f, 904f, 720f);
                }
            }

            using (GraphicsPath curve = new GraphicsPath())
            {
                if (smallOpt)
                {
                    curve.AddBezier(
                        new PointF(185f, 710f),
                        new PointF(355f, 710f),
                        new PointF(405f, 495f),
                        new PointF(515f, 520f));
                    curve.AddBezier(
                        new PointF(515f, 520f),
                        new PointF(615f, 542f),
                        new PointF(675f, 370f),
                        new PointF(805f, 295f));
                }
                else
                {
                    curve.AddBezier(
                        new PointF(175f, 695f),
                        new PointF(290f, 695f),
                        new PointF(345f, 515f),
                        new PointF(445f, 520f));
                    curve.AddBezier(
                        new PointF(445f, 520f),
                        new PointF(540f, 525f),
                        new PointF(555f, 635f),
                        new PointF(625f, 565f));
                    curve.AddBezier(
                        new PointF(625f, 565f),
                        new PointF(695f, 495f),
                        new PointF(715f, 360f),
                        new PointF(812f, 298f));
                }

                // 曲线下方极光余晖（TileFlipXY + 严格边界防 GDI+ 回绕）
                using (GraphicsPath area = (GraphicsPath)curve.Clone())
                {
                    PointF lastPt = smallOpt ? new PointF(805f, 295f) : new PointF(812f, 298f);
                    PointF firstPt = smallOpt ? new PointF(185f, 710f) : new PointF(175f, 695f);
                    area.AddLine(lastPt, new PointF(lastPt.X, 910f));
                    area.AddLine(new PointF(lastPt.X, 910f), new PointF(firstPt.X, 910f));
                    area.CloseFigure();

                    using (LinearGradientBrush aurora = new LinearGradientBrush(
                        new PointF(512f, 280f), new PointF(512f, 960f),
                        Color.White, Color.Transparent))
                    {
                        aurora.WrapMode = WrapMode.TileFlipXY;
                        ColorBlend acb = new ColorBlend(4);
                        acb.Positions = new float[] { 0f, 0.34f, 0.70f, 1f };
                        acb.Colors = new Color[] {
                            Color.FromArgb(smallOpt ? 96 : 82, 0x8a, 0xb4, 0xf8),
                            Color.FromArgb(smallOpt ? 42 : 34, 0x5b, 0x8d, 0xef),
                            Color.FromArgb(6,  0x5b, 0x8d, 0xef),
                            Color.FromArgb(0,  0x0f, 0x12, 0x18)
                        };
                        aurora.InterpolationColors = acb;
                        g.FillPath(aurora, area);
                    }
                }

                // 多层流光描边
                float baseW = smallOpt ? 88f : 42f;
                using (Pen glowOuter = new Pen(Color.FromArgb(smallOpt ? 45 : 32, 0x5b, 0x8d, 0xef), baseW * 2.5f))
                {
                    glowOuter.StartCap = LineCap.Round; glowOuter.EndCap = LineCap.Round; glowOuter.LineJoin = LineJoin.Round;
                    g.DrawPath(glowOuter, curve);
                }
                using (Pen glowMid = new Pen(Color.FromArgb(smallOpt ? 95 : 75, 0x8a, 0xb4, 0xf8), baseW * 1.55f))
                {
                    glowMid.StartCap = LineCap.Round; glowMid.EndCap = LineCap.Round; glowMid.LineJoin = LineJoin.Round;
                    g.DrawPath(glowMid, curve);
                }

                using (LinearGradientBrush strokeBrush = new LinearGradientBrush(
                    new PointF(175f, 700f), new PointF(820f, 290f),
                    Color.White, Color.White))
                {
                    ColorBlend scb = new ColorBlend(4);
                    scb.Positions = new float[] { 0f, 0.42f, 0.80f, 1f };
                    scb.Colors = new Color[] {
                        Color.FromArgb(255, 0x5b, 0x8d, 0xef),
                        Color.FromArgb(255, 0x8a, 0xb4, 0xf8),
                        Color.FromArgb(255, 0xc8, 0xdf, 0xff),
                        Color.FromArgb(255, 0xff, 0xff, 0xff)
                    };
                    strokeBrush.InterpolationColors = scb;
                    using (Pen mainPen = new Pen(strokeBrush, baseW))
                    {
                        mainPen.StartCap = LineCap.Round; mainPen.EndCap = LineCap.Round; mainPen.LineJoin = LineJoin.Round;
                        g.DrawPath(mainPen, curve);
                    }
                }

                if (!smallOpt)
                {
                    using (LinearGradientBrush coreBrush = new LinearGradientBrush(
                        new PointF(350f, 600f), new PointF(820f, 290f),
                        Color.FromArgb(40, 255, 255, 255),
                        Color.FromArgb(220, 255, 255, 255)))
                    using (Pen corePen = new Pen(coreBrush, 12f))
                    {
                        corePen.StartCap = LineCap.Round; corePen.EndCap = LineCap.Round; corePen.LineJoin = LineJoin.Round;
                        g.DrawPath(corePen, curve);
                    }
                }

                // 顶点星点
                PointF apex = smallOpt ? new PointF(805f, 295f) : new PointF(812f, 298f);
                float haloR = smallOpt ? 145f : 135f;
                FillRadialGlow(g, apex.X, apex.Y, haloR, haloR,
                    Color.FromArgb(smallOpt ? 200 : 180, 0xb4, 0xd0, 0xff),
                    Color.FromArgb(55, 0x8a, 0xb4, 0xf8), 0.45f);

                if (!smallOpt)
                {
                    using (GraphicsPath star = new GraphicsPath())
                    {
                        float sr = 66f, ir = 11f;
                        PointF[] spts = {
                            new PointF(apex.X, apex.Y - sr),
                            new PointF(apex.X + ir, apex.Y - ir),
                            new PointF(apex.X + sr, apex.Y),
                            new PointF(apex.X + ir, apex.Y + ir),
                            new PointF(apex.X, apex.Y + sr),
                            new PointF(apex.X - ir, apex.Y + ir),
                            new PointF(apex.X - sr, apex.Y),
                            new PointF(apex.X - ir, apex.Y - ir)
                        };
                        star.AddPolygon(spts);
                        using (SolidBrush sb = new SolidBrush(Color.FromArgb(210, 0xe8, 0xf4, 0xff)))
                            g.FillPath(sb, star);
                    }
                }

                float dotR = smallOpt ? 52f : 26f;
                using (SolidBrush coreDot = new SolidBrush(Color.White))
                    g.FillEllipse(coreDot, apex.X - dotR, apex.Y - dotR, dotR * 2f, dotR * 2f);
            }

            g.Clip = oldClip;
        }
    }

    static void DrawStatusBadge(Graphics g, PulseTrayBadge badge, bool smallOpt)
    {
        if (badge == PulseTrayBadge.None) return;

        Color mainCol, hiCol;
        switch (badge)
        {
            case PulseTrayBadge.Running:
                mainCol = ColDown;
                hiCol   = Color.FromArgb(255, 0x9e, 0xf5, 0xc2);
                break;
            case PulseTrayBadge.Updating:
                mainCol = ColWarn;
                hiCol   = Color.FromArgb(255, 0xff, 0xf3, 0xc2);
                break;
            case PulseTrayBadge.Sleeping:
                mainCol = ColAccent;
                hiCol   = Color.FromArgb(255, 0xd8, 0xe8, 0xff);
                break;
            case PulseTrayBadge.Error:
                mainCol = ColUp;
                hiCol   = Color.FromArgb(255, 0xff, 0xb8, 0xb5);
                break;
            default:
                return;
        }

        float dotR = smallOpt ? 155f : 112f;
        float ringPad = smallOpt ? 52f : 38f;
        float cx = smallOpt ? 825f : 842f;
        float cy = smallOpt ? 825f : 842f;

        FillRadialGlow(g, cx, cy, dotR + ringPad + 45f, dotR + ringPad + 45f,
            Color.FromArgb(90, mainCol), Color.FromArgb(0, mainCol), 0.5f);

        using (SolidBrush ringB = new SolidBrush(Color.FromArgb(255, 0x0c, 0x0f, 0x15)))
            g.FillEllipse(ringB, cx - dotR - ringPad, cy - dotR - ringPad, (dotR + ringPad) * 2f, (dotR + ringPad) * 2f);

        using (Pen ringRim = new Pen(Color.FromArgb(65, 0x8a, 0xb4, 0xf8), smallOpt ? 14f : 6f))
            g.DrawEllipse(ringRim, cx - dotR - ringPad, cy - dotR - ringPad, (dotR + ringPad) * 2f, (dotR + ringPad) * 2f);

        using (GraphicsPath dp = new GraphicsPath())
        {
            dp.AddEllipse(cx - dotR, cy - dotR, dotR * 2f, dotR * 2f);
            using (PathGradientBrush pgb = new PathGradientBrush(dp))
            {
                pgb.CenterPoint = new PointF(cx - dotR * 0.28f, cy - dotR * 0.28f);
                pgb.CenterColor = hiCol;
                pgb.SurroundColors = new Color[] { mainCol };
                g.FillPath(pgb, dp);
            }
        }
    }

    public static Bitmap Draw(int targetSize, PulseTrayBadge badge)
    {
        bool smallOpt = targetSize <= 24;
        using (Bitmap hi = new Bitmap(1024, 1024, PixelFormat.Format32bppArgb))
        {
            using (Graphics g = Graphics.FromImage(hi))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                g.CompositingQuality = CompositingQuality.HighQuality;
                g.Clear(Color.Transparent);

                DrawObsidianPulse(g, smallOpt);
                DrawStatusBadge(g, badge, smallOpt);
            }

            if (targetSize == 1024) return (Bitmap)hi.Clone();

            Bitmap mid = hi;
            Bitmap tempMid = null;
            if (targetSize <= 64)
            {
                tempMid = new Bitmap(256, 256, PixelFormat.Format32bppArgb);
                using (Graphics gm = Graphics.FromImage(tempMid))
                {
                    gm.InterpolationMode = InterpolationMode.HighQualityBicubic;
                    gm.PixelOffsetMode = PixelOffsetMode.HighQuality;
                    gm.CompositingQuality = CompositingQuality.HighQuality;
                    gm.Clear(Color.Transparent);
                    gm.DrawImage(hi, new Rectangle(0, 0, 256, 256), new Rectangle(0, 0, 1024, 1024), GraphicsUnit.Pixel);
                }
                mid = tempMid;
            }

            Bitmap dst = new Bitmap(targetSize, targetSize, PixelFormat.Format32bppArgb);
            using (Graphics gd = Graphics.FromImage(dst))
            {
                gd.InterpolationMode = InterpolationMode.HighQualityBicubic;
                gd.PixelOffsetMode = PixelOffsetMode.HighQuality;
                gd.CompositingQuality = CompositingQuality.HighQuality;
                gd.Clear(Color.Transparent);
                gd.DrawImage(mid, new Rectangle(0, 0, targetSize, targetSize), new Rectangle(0, 0, mid.Width, mid.Height), GraphicsUnit.Pixel);
            }
            if (tempMid != null) tempMid.Dispose();
            return dst;
        }
    }

    // 传统 ICO 帧：BITMAPINFOHEADER + 32bpp XOR(自下而上) + 1bpp AND（.NET Icon / Win32 兼容面最大）
    public static byte[] Dib(int s, PulseTrayBadge badge)
    {
        using (Bitmap bmp = Draw(s, badge))
        {
            BitmapData bd = bmp.LockBits(new Rectangle(0, 0, s, s), ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
            int stride = bd.Stride;
            byte[] px = new byte[Math.Abs(stride) * s];
            Marshal.Copy(bd.Scan0, px, 0, px.Length);
            bmp.UnlockBits(bd);
            if (stride < 0) { stride = -stride; }

            int maskStride = ((s + 31) / 32) * 4;
            int maskSize = maskStride * s;
            int total = 40 + s * s * 4 + maskSize;
            byte[] buf = new byte[total];
            using (MemoryStream ms = new MemoryStream(buf))
            using (BinaryWriter bw = new BinaryWriter(ms))
            {
                bw.Write(40);            // biSize
                bw.Write(s);             // biWidth
                bw.Write(s * 2);         // biHeight（含 AND mask）
                bw.Write((short)1);      // biPlanes
                bw.Write((short)32);     // biBitCount
                bw.Write(0);             // biCompression = BI_RGB
                bw.Write(s * s * 4);     // biSizeImage
                bw.Write(0); bw.Write(0); bw.Write(0); bw.Write(0);
                for (int y = s - 1; y >= 0; y--) bw.Write(px, y * stride, s * 4);
                bw.Write(new byte[maskSize]);
            }
            return buf;
        }
    }
}
'@

function Write-IcoFile {
    param(
        [string]$Path,
        [int[]]$Sizes,
        [PulseTrayBadge]$Badge
    )
    $fullPath = [System.IO.Path]::GetFullPath($Path)
    $dir = Split-Path -Parent $fullPath
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }

    $frames = @()
    foreach ($s in $Sizes) {
        $frames += , [PanelIconV2]::Dib($s, $Badge)
    }

    $fs = [System.IO.File]::Create($fullPath)
    try {
        $bw = New-Object System.IO.BinaryWriter($fs)
        $bw.Write([UInt16]0)
        $bw.Write([UInt16]1)
        $bw.Write([UInt16]$Sizes.Count)
        $offset = 6 + 16 * $Sizes.Count
        for ($i = 0; $i -lt $Sizes.Count; $i++) {
            $s = $Sizes[$i]
            $dim = if ($s -ge 256) { 0 } else { $s }
            $bw.Write([byte]$dim)
            $bw.Write([byte]$dim)
            $bw.Write([byte]0)
            $bw.Write([byte]0)
            $bw.Write([UInt16]1)
            $bw.Write([UInt16]32)
            $bw.Write([UInt32]$frames[$i].Length)
            $bw.Write([UInt32]$offset)
            $offset += $frames[$i].Length
        }
        foreach ($f in $frames) { $bw.Write($f) }
        $bw.Flush()
    } finally {
        $fs.Close()
    }

    $len = (Get-Item -LiteralPath $fullPath).Length
    Write-Host ("ico -> {0} ({1:N0} bytes, {2} frames)" -f $fullPath, $len, $Sizes.Count)
}

$repoRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$appSizes  = @(16, 24, 32, 48, 64, 128, 256)
$traySizes = @(16, 24, 32, 48)

# 1. 主图标 app\web\panel-v2.ico（7 帧 DIB）
$outPath = [System.IO.Path]::GetFullPath($Out)
Write-IcoFile -Path $outPath -Sizes $appSizes -Badge ([PulseTrayBadge]::None)

# 2. 同步 shell\PanelShell\Assets\panel-v2.ico
$shellIco = Join-Path $repoRoot 'shell\PanelShell\Assets\panel-v2.ico'
$shellDir = Split-Path -Parent $shellIco
if (-not (Test-Path -LiteralPath $shellDir)) { New-Item -ItemType Directory -Force -Path $shellDir | Out-Null }
Copy-Item -LiteralPath $outPath -Destination $shellIco -Force
Write-Host ("synced -> {0}" -f $shellIco)

# 3. 同步 desktop\assets\icon_app.ico（7 帧 DIB）+ 4 态托盘图标（16/24/32/48 帧 DIB）
$desktopAssets = Join-Path $repoRoot 'desktop\assets'
if (-not (Test-Path -LiteralPath $desktopAssets)) { New-Item -ItemType Directory -Force -Path $desktopAssets | Out-Null }
$desktopAppIco = Join-Path $desktopAssets 'icon_app.ico'
Copy-Item -LiteralPath $outPath -Destination $desktopAppIco -Force
Write-Host ("synced -> {0}" -f $desktopAppIco)

Write-IcoFile -Path (Join-Path $desktopAssets 'tray_running.ico')  -Sizes $traySizes -Badge ([PulseTrayBadge]::Running)
Write-IcoFile -Path (Join-Path $desktopAssets 'tray_updating.ico') -Sizes $traySizes -Badge ([PulseTrayBadge]::Updating)
Write-IcoFile -Path (Join-Path $desktopAssets 'tray_sleeping.ico') -Sizes $traySizes -Badge ([PulseTrayBadge]::Sleeping)
Write-IcoFile -Path (Join-Path $desktopAssets 'tray_error.ico')    -Sizes $traySizes -Badge ([PulseTrayBadge]::Error)

# 4. 可选预览图输出（仅显式传 -PreviewDir 时才生成，默认不写任何临时目录）
if (-not [string]::IsNullOrWhiteSpace($PreviewDir)) {
    $prevFull = [System.IO.Path]::GetFullPath($PreviewDir)
    if (-not (Test-Path -LiteralPath $prevFull)) { New-Item -ItemType Directory -Force -Path $prevFull | Out-Null }
    $bmp256 = [PanelIconV2]::Draw(256, [PulseTrayBadge]::None)
    $bmp256.Save((Join-Path $prevFull 'panel_icon_256.png'), [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp256.Dispose()
    foreach ($ps in 16, 24, 32, 48) {
        $b = [PanelIconV2]::Draw($ps, [PulseTrayBadge]::None)
        $b.Save((Join-Path $prevFull "panel_icon_$($ps).png"), [System.Drawing.Imaging.ImageFormat]::Png)
        $b.Dispose()
    }
    Write-Host ("previews -> {0}\panel_icon_*.png" -f $prevFull)
}

# 5. 同步 ProgramData 快捷方式图标（无权限时温和告警，不阻断构建）
if (-not $SkipProgramData) {
    $pubDir = 'C:\ProgramData\PanelV2'
    try {
        if (-not (Test-Path -LiteralPath $pubDir)) { New-Item -ItemType Directory -Force -Path $pubDir | Out-Null }
        Copy-Item -LiteralPath $outPath -Destination (Join-Path $pubDir 'panel-v2.ico') -Force
        Write-Host ("copied -> {0}" -f (Join-Path $pubDir 'panel-v2.ico'))
    } catch {
        Write-Warning "同步到 ProgramData 失败：$($_.Exception.Message)"
    }
}
