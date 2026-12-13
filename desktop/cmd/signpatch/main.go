// 职责：热更新补丁 Ed25519 密钥生成与签名工具（仅用 Go 标准库 crypto/ed25519）。
// 上游：CI 或本地 desktop/scripts/build_patch.ps1 打包产出 patch-latest.zip 与 BATTLE_PANEL_SIGN_KEY。
// 下游：产出 version.json 与 patch_sig.json，供 BattlePanel.exe 热更引擎离线/在线验签防篡改。
package main

import (
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type VersionManifest struct {
	Version    string `json:"version"`
	Commit     string `json:"commit"`
	BuiltAt    string `json:"built_at"`
	Summary    string `json:"summary"`
	URL        string `json:"url"`
	Size       int64  `json:"size"`
	SHA256     string `json:"sha256"`
	Signature  string `json:"signature"`
	PublicKey  string `json:"public_key"`
	MinRuntime string `json:"min_runtime"`
	Unsigned   bool   `json:"unsigned"`
}

type PatchSignature struct {
	Version   string `json:"version"`
	Commit    string `json:"commit"`
	BuiltAt   string `json:"built_at"`
	Size      int64  `json:"size"`
	SHA256    string `json:"sha256"`
	Signature string `json:"signature"`
	PublicKey string `json:"public_key"`
	Unsigned  bool   `json:"unsigned"`
}

func canonicalPayload(version, commit string, size int64, shaHex string) []byte {
	return []byte(fmt.Sprintf("battlepanel-patch-v1\n%s\n%s\n%d\n%s\n", version, commit, size, strings.ToLower(shaHex)))
}

func parsePrivateKey(raw string) (ed25519.PrivateKey, error) {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return nil, fmt.Errorf("empty private key")
	}
	var b []byte
	var err error
	if len(raw) == 64 || len(raw) == 128 {
		if decoded, hexErr := hex.DecodeString(raw); hexErr == nil {
			b = decoded
		}
	}
	if len(b) == 0 {
		b, err = base64.StdEncoding.DecodeString(raw)
		if err != nil {
			b, err = base64.RawStdEncoding.DecodeString(raw)
			if err != nil {
				return nil, fmt.Errorf("decode key (expect base64 or hex): %w", err)
			}
		}
	}
	switch len(b) {
	case ed25519.SeedSize:
		return ed25519.NewKeyFromSeed(b), nil
	case ed25519.PrivateKeySize:
		return ed25519.PrivateKey(b), nil
	default:
		return nil, fmt.Errorf("invalid ed25519 private key length %d (expect 32 or 64 bytes)", len(b))
	}
}

func hashFile(path string) (int64, string, error) {
	f, err := os.Open(path)
	if err != nil {
		return 0, "", err
	}
	defer f.Close()
	h := sha256.New()
	n, err := io.Copy(h, f)
	if err != nil {
		return 0, "", err
	}
	return n, hex.EncodeToString(h.Sum(nil)), nil
}

func writeJSON(path string, v any) error {
	if dir := filepath.Dir(path); dir != "" && dir != "." {
		if err := os.MkdirAll(dir, 0o755); err != nil {
			return err
		}
	}
	data, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		return err
	}
	data = append(data, '\n')
	return os.WriteFile(path, data, 0o644)
}

func main() {
	keygen := flag.Bool("keygen", false, "generate a new Ed25519 key pair")
	sign := flag.Bool("sign", false, "sign a patch zip and output version.json & patch_sig.json")
	zipPath := flag.String("zip", "", "path to patch zip file")
	keyFlag := flag.String("key", "", "Ed25519 private key (base64/hex); defaults to env BATTLE_PANEL_SIGN_KEY")
	version := flag.String("version", "", "patch version string")
	commit := flag.String("commit", "unknown", "git commit sha")
	summary := flag.String("summary", "Rolling hotfix patch", "one-line change summary")
	dlURL := flag.String("url", "", "primary download URL for patch zip")
	minRuntime := flag.String("min-runtime", "3.12", "minimum portable runtime version")
	outVersion := flag.String("out-version", "version.json", "output path for version.json")
	outSig := flag.String("out-sig", "patch_sig.json", "output path for patch_sig.json")
	allowUnsigned := flag.Bool("allow-unsigned", false, "allow generating unsigned manifest when key is absent")
	flag.Parse()

	if *keygen {
		pub, priv, err := ed25519.GenerateKey(rand.Reader)
		if err != nil {
			fmt.Fprintf(os.Stderr, "[signpatch] keygen failed: %v\n", err)
			os.Exit(1)
		}
		fmt.Printf("PUBLIC_KEY_B64=%s\n", base64.StdEncoding.EncodeToString(pub))
		fmt.Printf("PRIVATE_KEY_B64=%s\n", base64.StdEncoding.EncodeToString(priv))
		fmt.Printf("PRIVATE_SEED_B64=%s\n", base64.StdEncoding.EncodeToString(priv.Seed()))
		return
	}

	if !*sign {
		fmt.Fprintln(os.Stderr, "Usage: signpatch -keygen | signpatch -sign -zip <patch.zip> [-key <b64>] [-version <ver>] ...")
		os.Exit(2)
	}
	if strings.TrimSpace(*zipPath) == "" {
		fmt.Fprintln(os.Stderr, "[signpatch] -zip is required")
		os.Exit(2)
	}

	size, shaHex, err := hashFile(*zipPath)
	if err != nil {
		fmt.Fprintf(os.Stderr, "[signpatch] hash %s failed: %v\n", *zipPath, err)
		os.Exit(1)
	}

	builtAt := time.Now().UTC().Format(time.RFC3339)
	ver := strings.TrimSpace(*version)
	if ver == "" {
		shortSha := *commit
		if len(shortSha) > 7 {
			shortSha = shortSha[:7]
		}
		ver = time.Now().UTC().Format("2006.01.02") + "+" + shortSha
	}

	rawKey := strings.TrimSpace(*keyFlag)
	if rawKey == "" {
		rawKey = strings.TrimSpace(os.Getenv("BATTLE_PANEL_SIGN_KEY"))
	}

	var sigB64, pubB64 string
	unsigned := false
	if rawKey == "" {
		if !*allowUnsigned {
			fmt.Fprintln(os.Stderr, "[signpatch] missing signing key (-key or BATTLE_PANEL_SIGN_KEY); pass -allow-unsigned for local dev")
			os.Exit(1)
		}
		unsigned = true
	} else {
		priv, err := parsePrivateKey(rawKey)
		if err != nil {
			fmt.Fprintf(os.Stderr, "[signpatch] invalid key: %v\n", err)
			os.Exit(1)
		}
		payload := canonicalPayload(ver, *commit, size, shaHex)
		sig := ed25519.Sign(priv, payload)
		pub := priv.Public().(ed25519.PublicKey)
		sigB64 = base64.StdEncoding.EncodeToString(sig)
		pubB64 = base64.StdEncoding.EncodeToString(pub)
	}

	vm := VersionManifest{
		Version:    ver,
		Commit:     *commit,
		BuiltAt:    builtAt,
		Summary:    *summary,
		URL:        *dlURL,
		Size:       size,
		SHA256:     shaHex,
		Signature:  sigB64,
		PublicKey:  pubB64,
		MinRuntime: *minRuntime,
		Unsigned:   unsigned,
	}
	ps := PatchSignature{
		Version:   ver,
		Commit:    *commit,
		BuiltAt:   builtAt,
		Size:      size,
		SHA256:    shaHex,
		Signature: sigB64,
		PublicKey: pubB64,
		Unsigned:  unsigned,
	}

	if err := writeJSON(*outVersion, vm); err != nil {
		fmt.Fprintf(os.Stderr, "[signpatch] write %s failed: %v\n", *outVersion, err)
		os.Exit(1)
	}
	if err := writeJSON(*outSig, ps); err != nil {
		fmt.Fprintf(os.Stderr, "[signpatch] write %s failed: %v\n", *outSig, err)
		os.Exit(1)
	}
	fmt.Printf("[signpatch] signed=%v version=%s size=%d sha256=%s\n", !unsigned, ver, size, shaHex[:12])
}
