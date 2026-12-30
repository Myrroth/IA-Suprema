from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from ia_suprema.web.server import LumaActionPayload, create_app


class FakeLuma:
    def __init__(self):
        self.action = {
            "kind": "action",
            "action_id": "a" * 32,
            "tool": "open_application",
            "arguments": {"app": "brave"},
        }
        self.resolved = []

    def pending_action(self):
        return self.action

    def resolve_pending_action(self, approved, action_id):
        self.resolved.append((approved, action_id))
        self.action = None
        return {"kind": "message", "text": "Decisão recebida."}


class ApprovalBridgeRouteTests(unittest.TestCase):
    def _app(self, temporary):
        manager = SimpleNamespace(workspace=Path(temporary))
        with patch("ia_suprema.web.server.ensure_internal_token", return_value="internal-secret"), \
             patch("ia_suprema.web.server.BrainService", return_value=object()), \
             patch("ia_suprema.web.luma.LumaWebService", return_value=FakeLuma()):
            return create_app(manager=manager, mobile_store=object())

    def test_internal_pending_action_route_returns_the_preview(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = self._app(temporary)
            route = next(
                item for item in app.routes
                if getattr(item, "path", None) == "/api/internal/luma/pending-action"
            )
            result = asyncio.run(route.endpoint())
            self.assertEqual(result["action"]["tool"], "open_application")
            self.assertEqual(result["action"]["action_id"], "a" * 32)
            self.assertTrue(route.dependencies)

    def test_internal_action_route_resolves_only_the_supplied_action_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = self._app(temporary)
            route = next(
                item for item in app.routes
                if getattr(item, "path", None) == "/api/internal/luma/action"
            )
            payload = LumaActionPayload(approved=True, action_id="a" * 32)
            result = asyncio.run(route.endpoint(payload))
            self.assertEqual(result["text"], "Decisão recebida.")
            self.assertEqual(app.state.luma.resolved, [(True, "a" * 32)])
            self.assertTrue(route.dependencies)

    def test_internal_action_route_rejects_missing_action_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = self._app(temporary)
            route = next(
                item for item in app.routes
                if getattr(item, "path", None) == "/api/internal/luma/action"
            )
            payload = LumaActionPayload(approved=False)
            with self.assertRaises(Exception):
                asyncio.run(route.endpoint(payload))
            self.assertEqual(app.state.luma.resolved, [])



    def test_public_chat_endpoint_cannot_approve_actions(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = self._app(temporary)
            route = next(
                item for item in app.routes
                if getattr(item, "path", None) == "/api/luma/action"
            )
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(route.endpoint(LumaActionPayload(approved=True)))
            self.assertEqual(raised.exception.status_code, 403)

if __name__ == "__main__":
    unittest.main()
