# -*- coding: utf-8 -*-
"""QMT 整推行情与 AMV 实时快照提供方插件入口（feed_qmt）：注册钩子，返回空路由。"""
from __future__ import annotations

from fastapi import APIRouter

from app.core.contract import PluginContext
from app.plugins.feed_qmt import amv_live as _amv, quote_feed as _qf

def register(ctx: PluginContext) -> APIRouter:
    _qf.set_context(ctx)
    _amv.set_context(ctx)
    for k, fn in (("feed.provider", _qf.get_feed), ("feed.start", _qf.start_feed), ("feed.stop", _qf.stop_feed), ("amv_live.provider", _amv.get_amv_live_provider)):
        ctx.register_hook(k, fn)
    return APIRouter()
