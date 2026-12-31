from __future__ import annotations

import asyncio
import base64
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any


PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
SCREENCAST = "org.freedesktop.portal.ScreenCast"
REMOTE_DESKTOP = "org.freedesktop.portal.RemoteDesktop"
REQUEST = "org.freedesktop.portal.Request"
SESSION = "org.freedesktop.portal.Session"
MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_MAX_WIDTH = 960
IMAGE_MAX_HEIGHT = 540

KEYSYMS = {
    "ENTER": 0xFF0D, "ESCAPE": 0xFF1B, "TAB": 0xFF09,
    "SPACE": 0x20, "BACKSPACE": 0xFF08, "UP": 0xFF52,
    "DOWN": 0xFF54, "LEFT": 0xFF51, "RIGHT": 0xFF53,
    "HOME": 0xFF50, "END": 0xFF57, "PAGEUP": 0xFF55,
    "PAGEDOWN": 0xFF56,
}
MODIFIERS = {"CTRL": 0xFFE3, "SHIFT": 0xFFE1, "ALT": 0xFFE9}
SHORTCUTS = {
    "CTRL+L": ("CTRL", 0x006C),
    "CTRL+T": ("CTRL", 0x0074),
    "CTRL+W": ("CTRL", 0x0077),
    "CTRL+R": ("CTRL", 0x0072),
    "CTRL+A": ("CTRL", 0x0061),
    "CTRL+C": ("CTRL", 0x0063),
    "CTRL+V": ("CTRL", 0x0076),
    "CTRL+X": ("CTRL", 0x0078),
    "CTRL+Z": ("CTRL", 0x007A),
    "CTRL+SHIFT+T": ("CTRL", "SHIFT", 0x0074),
    "ALT+TAB": ("ALT", 0xFF09),
    "ALT+F4": ("ALT", 0xFFC1),
}
BUTTONS = {"click": 0x110, "double_click": 0x110, "right_click": 0x111}


def _unwrap(value: Any) -> Any:
    if hasattr(value, "value") and value.__class__.__name__ == "Variant":
        return _unwrap(value.value)
    if isinstance(value, dict):
        return {key: _unwrap(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return type(value)(_unwrap(item) for item in value)
    return value


def _parse_dimensions(value: Any) -> tuple[int, int] | None:
    value = _unwrap(value)
    if isinstance(value, str):
        parts = value.lower().replace(" ", "").split("x", 1)
        if len(parts) == 2:
            try:
                value = (int(parts[0]), int(parts[1]))
            except ValueError:
                return None
    if isinstance(value, (tuple, list)) and len(value) >= 2:
        try:
            width, height = int(value[0]), int(value[1])
        except (TypeError, ValueError):
            return None
        if 0 < width <= 32768 and 0 < height <= 32768:
            return width, height
    return None


def scaled_dimensions(source: tuple[int, int]) -> tuple[int, int]:
    """Fit a source frame inside the model's image budget without distorting it."""
    width, height = source
    if width <= 0 or height <= 0:
        raise ValueError("Dimensões da tela inválidas.")
    scale = min(1.0, IMAGE_MAX_WIDTH / width, IMAGE_MAX_HEIGHT / height)
    result_width = max(2, int(width * scale) // 2 * 2)
    result_height = max(2, int(height * scale) // 2 * 2)
    return result_width, result_height


def normalize_key(value: str) -> tuple[tuple[int, ...], int]:
    """Return approved modifier keysyms and the final key; reject all other input."""
    if not isinstance(value, str) or len(value) > 32:
        raise ValueError("Atalho inválido.")
    key = value.strip().upper().replace(" ", "")
    if key in SHORTCUTS:
        raw = SHORTCUTS[key]
        return tuple(MODIFIERS[item] for item in raw[:-1]), int(raw[-1])
    if key in KEYSYMS:
        return (), KEYSYMS[key]
    raise ValueError(
        "Tecla não permitida. Use Enter, Escape, Tab, setas, Home/End, PageUp/PageDown "
        "ou um atalho explícito como CTRL+L, CTRL+T e ALT+TAB."
    )



def check_gstreamer_elements() -> None:
    """Fail early with the exact Arch package when a required GStreamer element is missing."""
    inspector = shutil.which("gst-inspect-1.0")
    if not inspector:
        raise RuntimeError(
            "O GStreamer está incompleto: não encontrei gst-inspect-1.0. "
            "Instale o pacote 'gstreamer' com 'sudo pacman -S --needed gstreamer'."
        )

    for element, package in (
        ("pipewiresrc", "gst-plugin-pipewire"),
        ("jpegenc", "gst-plugins-good"),
    ):
        try:
            result = subprocess.run(
                [inspector, element], capture_output=True, text=True,
                timeout=8, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"A verificação do elemento GStreamer '{element}' excedeu o tempo limite."
            ) from exc
        if result.returncode != 0:
            raise RuntimeError(
                f"O GStreamer não encontrou o elemento obrigatório '{element}'. "
                f"No CachyOS/Arch, instale o pacote '{package}' e reconstrua o registro "
                "de plugins com:\n"
                f"sudo pacman -S --needed {package}\n"
                "rm -f ~/.cache/gstreamer-1.0/registry.*.bin\n"
                f"gst-inspect-1.0 {element}"
            )

class DesktopPortal:
    """On-demand Wayland screen capture and explicitly granted desktop input.

    A private asyncio thread owns the D-Bus connection for the whole session.
    Screen frames are obtained one at a time through PipeWire/GStreamer and are
    never written to persistent storage.
    """

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._loop_error: str | None = None
        self._bus: Any = None
        self._session_handle: str | None = None
        self._session_kind: str | None = None
        self._pipewire_fd: int | None = None
        self._stream_id: int | None = None
        self._stream_target: str | None = None
        self._logical_size: tuple[int, int] | None = None
        self._image_size: tuple[int, int] | None = None
        self._devices = 0
        self._persistence_active = False
        self._pending: dict[str, asyncio.Future] = {};
        self._handler: Any = None
        self._response_match_rule = (
            "type=\'signal\',sender=\'org.freedesktop.portal.Desktop\',"
            "interface=\'org.freedesktop.portal.Request\',member=\'Response\'"
        )
        self._lock = threading.RLock()

    def _start_loop(self) -> None:
        if self._thread and self._thread.is_alive():
            return

        def runner() -> None:
            try:
                loop = asyncio.new_event_loop()
                self._loop = loop
                asyncio.set_event_loop(loop)
                self._ready.set()
                loop.run_forever()
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.close()
            except Exception as exc:
                self._loop_error = str(exc)
                self._ready.set()

        self._ready.clear()
        self._thread = threading.Thread(
            target=runner, name="luma-desktop-portal", daemon=True
        )
        self._thread.start()
        if not self._ready.wait(5) or self._loop is None:
            raise RuntimeError("Não consegui iniciar o serviço local do portal de desktop.")
        if self._loop_error:
            raise RuntimeError(self._loop_error)

    def _submit(self, coroutine: Any, timeout: float = 100) -> Any:
        self._start_loop()
        assert self._loop is not None
        future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        try:
            return future.result(timeout=timeout)
        except TimeoutError as exc:
            future.cancel()
            raise RuntimeError("A autorização/captura do portal excedeu o tempo limite.") from exc

    async def _connect(self) -> None:
        if self._bus is not None:
            return
        try:
            from dbus_next import Message, MessageType
            from dbus_next.aio import MessageBus
        except ImportError as exc:
            raise RuntimeError(
                "A captura Wayland exige a dependência dbus-next. Instale a Luma com "
                "'pip install -e .[desktop]' no ambiente Python usado pelo comando luma."
            ) from exc
        self._Message = Message
        self._MessageType = MessageType
        self._bus = await MessageBus(negotiate_unix_fd=True).connect()
        self._handler = self._on_message
        self._bus.add_message_handler(self._handler)
        # Low-level dbus-next handlers receive only messages routed by the
        # daemon. Subscribe to portal Request.Response before issuing requests.
        match_reply = await self._bus.call(Message(
            destination="org.freedesktop.DBus",
            path="/org/freedesktop/DBus",
            interface="org.freedesktop.DBus",
            member="AddMatch",
            signature="s",
            body=[self._response_match_rule],
        ))
        if match_reply.message_type == MessageType.ERROR:
            self._bus.remove_message_handler(self._handler)
            self._bus.disconnect()
            self._bus = None
            self._handler = None
            raise RuntimeError(
                "Não consegui assinar respostas do portal no D-Bus: "
                + str(match_reply.body[0] if match_reply.body else match_reply.error_name)
            )

    def _on_message(self, message: Any) -> bool:
        if (
            message.message_type == self._MessageType.SIGNAL
            and message.interface == REQUEST
            and message.member == "Response"
        ):
            future = self._pending.get(message.path)
            if future is not None and not future.done():
                try:
                    future.set_result((int(message.body[0]), _unwrap(message.body[1])))
                except (IndexError, TypeError, ValueError):
                    future.set_exception(RuntimeError("Resposta inválida do portal XDG."))
            return True
        return False

    async def _portal_request(
        self, interface: str, member: str, signature: str, body: list[Any],
        options: dict[str, Any], *, timeout: float = 90,
    ) -> dict[str, Any]:
        from dbus_next import Variant

        await self._connect()
        token = uuid.uuid4().hex[:16]
        options = dict(options)
        options["handle_token"] = Variant("s", token)
        sender = str(self._bus.unique_name or "").lstrip(":").replace(".", "_")
        request_path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        future = asyncio.get_running_loop().create_future()
        self._pending[request_path] = future
        message = self._Message(
            destination=PORTAL_BUS,
            path=PORTAL_PATH,
            interface=interface,
            member=member,
            signature=signature,
            body=[*body, options],
        )
        try:
            reply = await self._bus.call(message)
            if reply.message_type == self._MessageType.ERROR:
                raise RuntimeError(str(reply.body[0] if reply.body else reply.error_name))
            response, result = await asyncio.wait_for(future, timeout=timeout)
            if response != 0:
                reason = "solicitação cancelada pelo usuário" if response == 1 else "o portal recusou a solicitação"
                raise RuntimeError(f"Acesso ao desktop não concedido: {reason}.")
            if not isinstance(result, dict):
                raise RuntimeError("O portal retornou uma resposta sem os dados esperados.")
            return result
        except asyncio.TimeoutError as exc:
            raise RuntimeError("O portal não respondeu à solicitação de acesso em 90 segundos.") from exc
        finally:
            self._pending.pop(request_path, None)

    async def _method(self, interface: str, member: str, signature: str, body: list[Any]) -> Any:
        await self._connect()
        reply = await self._bus.call(self._Message(
            destination=PORTAL_BUS, path=PORTAL_PATH, interface=interface,
            member=member, signature=signature, body=body,
        ))
        if reply.message_type == self._MessageType.ERROR:
            raise RuntimeError(str(reply.body[0] if reply.body else reply.error_name))
        return reply

    @staticmethod
    def _installed_kde_portal_version() -> tuple[int, int, int] | None:
        """Read the installed Arch package version; never infer it from Plasma alone."""
        pacman = shutil.which("pacman")
        if not pacman:
            return None
        try:
            result = subprocess.run(
                [pacman, "-Q", "xdg-desktop-portal-kde"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode != 0:
            return None
        fields = result.stdout.strip().split()
        if len(fields) < 2 or fields[0] != "xdg-desktop-portal-kde":
            return None
        version = fields[1].split("-", 1)[0].split(".")
        if len(version) < 3:
            return None
        try:
            return tuple(int(part) for part in version[:3])
        except ValueError:
            return None

    async def _portal_interface_version(self, interface: str) -> int:
        await self._connect()
        reply = await self._bus.call(self._Message(
            destination=PORTAL_BUS,
            path=PORTAL_PATH,
            interface="org.freedesktop.DBus.Properties",
            member="Get",
            signature="ss",
            body=[interface, "version"],
        ))
        if reply.message_type == self._MessageType.ERROR or not reply.body:
            raise RuntimeError("O portal não informa a versão da interface de controle remoto.")
        try:
            return int(_unwrap(reply.body[0]))
        except (TypeError, ValueError) as exc:
            raise RuntimeError("O portal retornou uma versão de interface inválida.") from exc

    async def _check_persistent_support(self) -> None:
        remote_version = await self._portal_interface_version(REMOTE_DESKTOP)
        if remote_version < 2:
            raise RuntimeError(
                "Este portal não oferece RemoteDesktop v2/restore_token; "
                "a Luma só pode autorizar o controle nesta sessão."
            )
        kde_version = self._installed_kde_portal_version()
        if kde_version is None or kde_version < (6, 6, 6):
            raise RuntimeError(
                "A persistência exige xdg-desktop-portal-kde 6.6.6 ou mais recente. "
                "Atualize o portal KDE; o modo por sessão continua disponível."
            )
        from .desktop_secrets import probe_secret_service
        try:
            await asyncio.to_thread(probe_secret_service)
        except RuntimeError as exc:
            raise RuntimeError(
                "Persistência desativada: o Secret Service/KDE Wallet não está pronto. "
                + str(exc)
            ) from exc

    async def _open_session(self, with_input: bool, *, persistent: bool = False) -> None:
        from dbus_next import Variant

        if self._session_handle:
            if with_input and self._session_kind == "remote":
                if not persistent or self._persistence_active:
                    return
                # Upgrade a currently authorized session only after a fresh portal
                # consent flow; do not silently pretend the old session is persistent.
                await self._close_session()
            elif not with_input and self._session_kind == "screencast":
                return
            else:
                await self._close_session()

        if persistent and not with_input:
            raise RuntimeError("Persistência só pode ser solicitada junto ao controle de teclado/ponteiro.")
        if persistent:
            await self._check_persistent_support()

        await self._connect()
        interface = REMOTE_DESKTOP if with_input else SCREENCAST
        created = await self._portal_request(
            interface, "CreateSession", "a{sv}", [],
            {"session_handle_token": Variant("s", "luma_" + uuid.uuid4().hex[:12])},
        )
        session = created.get("session_handle")
        if not isinstance(session, str) or not session.startswith("/"):
            raise RuntimeError("O portal não retornou uma sessão válida.")
        self._session_handle = session
        self._session_kind = "remote" if with_input else "screencast"
        try:
            if with_input:
                device_options = {"types": Variant("u", 3)}
                restore_token = None
                if persistent:
                    from .desktop_secrets import load_restore_token
                    restore_token = await asyncio.to_thread(load_restore_token)
                    device_options["persist_mode"] = Variant("u", 2)
                    if restore_token:
                        device_options["restore_token"] = Variant("s", restore_token)
                await self._portal_request(
                    REMOTE_DESKTOP, "SelectDevices", "oa{sv}", [session],
                    device_options,
                )
            await self._portal_request(
                SCREENCAST, "SelectSources", "oa{sv}", [session],
                {
                    "types": Variant("u", 1),
                    "multiple": Variant("b", False),
                    "cursor_mode": Variant("u", 2),
                },
            )
            starter = REMOTE_DESKTOP if with_input else SCREENCAST
            started = await self._portal_request(
                starter, "Start", "osa{sv}", [session, ""], {},
            )
            self._persistence_active = False
            if with_input and persistent:
                from .desktop_secrets import clear_restore_token, store_restore_token
                new_restore_token = started.get("restore_token")
                if isinstance(new_restore_token, str) and new_restore_token:
                    try:
                        await asyncio.to_thread(store_restore_token, new_restore_token)
                    except Exception:
                        try:
                            await asyncio.to_thread(clear_restore_token)
                        except Exception:
                            pass
                        raise
                    self._persistence_active = True
                else:
                    # The KDE dialog may have denied the "restore session" choice.
                    # Start still granted this session, but the old single-use token
                    # is no longer valid after a restore attempt.
                    await asyncio.to_thread(clear_restore_token)
            streams = started.get("streams", [])
            if not isinstance(streams, list) or not streams:
                raise RuntimeError("O portal autorizou a sessão, mas não retornou um fluxo de tela.")
            stream = streams[0]
            if not isinstance(stream, (tuple, list)) or len(stream) < 2:
                raise RuntimeError("O portal retornou um fluxo de tela inválido.")
            self._stream_id = int(stream[0])
            properties = _unwrap(stream[1]) if isinstance(stream[1], dict) else {}
            serial = properties.get("pipewire-serial")
            self._stream_target = str(serial) if serial is not None else None
            self._logical_size = _parse_dimensions(properties.get("logical_size"))
            source_size = _parse_dimensions(properties.get("size"))
            if not self._logical_size:
                self._logical_size = source_size
            if not source_size:
                source_size = self._logical_size or (1920, 1080)
            self._image_size = scaled_dimensions(source_size)
            self._devices = int(started.get("devices", 0)) if with_input else 0

            opened = await self._method(SCREENCAST, "OpenPipeWireRemote", "oa{sv}", [session, {}])
            if not opened.unix_fds or not opened.body:
                raise RuntimeError("O portal não disponibilizou um descritor PipeWire.")
            fd_index = int(opened.body[0])
            if not 0 <= fd_index < len(opened.unix_fds):
                raise RuntimeError("Descritor PipeWire inválido.")
            self._pipewire_fd = os.dup(opened.unix_fds[fd_index])
        except Exception:
            if persistent and with_input:
                try:
                    from .desktop_secrets import clear_restore_token
                    await asyncio.to_thread(clear_restore_token)
                except Exception:
                    pass
            await self._close_session()
            raise

    async def _close_session(self) -> None:
        if self._pipewire_fd is not None:
            try:
                os.close(self._pipewire_fd)
            except OSError:
                pass
            self._pipewire_fd = None
        session = self._session_handle
        self._session_handle = None
        self._session_kind = None
        self._stream_id = None
        self._stream_target = None
        self._logical_size = None
        self._image_size = None
        self._devices = 0
        self._persistence_active = False
        if session and self._bus is not None:
            try:
                await self._bus.call(self._Message(
                    destination=PORTAL_BUS, path=session, interface=SESSION,
                    member="Close", signature="", body=[],
                ))
            except Exception:
                pass

    async def _capture(self) -> tuple[str, dict[str, int]]:
        await self._open_session(with_input=self._session_kind == "remote")
        gst = shutil.which("gst-launch-1.0")
        if not gst:
            raise RuntimeError(
                "O GStreamer não está instalado. No CachyOS/Arch, instale os pacotes "
                "'gstreamer', 'gst-plugins-base', 'gst-plugins-good' e 'gst-plugin-pipewire'."
            )
        check_gstreamer_elements()
        if self._pipewire_fd is None or self._stream_id is None or self._image_size is None:
            raise RuntimeError("A sessão de captura não está pronta.")
        width, height = self._image_size
        with tempfile.TemporaryDirectory(prefix="luma-frame-") as temporary:
            output = Path(temporary) / "screen.jpg"
            command = [
                gst, "-q", "pipewiresrc", f"fd={self._pipewire_fd}",
                *([f"target-object={self._stream_target}"] if self._stream_target else [f"path={self._stream_id}"]),
                "num-buffers=1", "!", "queue", "max-size-buffers=1",
                "!", "videoconvert", "!", "videoscale", "!",
                f"video/x-raw,width={width},height={height}",
                "!", "jpegenc", "quality=72", "!", "filesink",
                f"location={output}",
            ]
            try:
                completed = subprocess.run(
                    command, capture_output=True, text=True, timeout=20,
                    check=False, pass_fds=(self._pipewire_fd,),
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("O PipeWire demorou demais para entregar um quadro da tela.") from exc
            except OSError as exc:
                raise RuntimeError("Não consegui iniciar o GStreamer para capturar a tela: " + str(exc)[:300]) from exc
            if completed.returncode or not output.is_file():
                detail = (completed.stderr or completed.stdout or "").strip()[-900:]
                raise RuntimeError("A captura PipeWire falhou." + (f" {detail}" if detail else ""))
            image = output.read_bytes()
            if not image or len(image) > MAX_IMAGE_BYTES:
                raise RuntimeError("O quadro retornado está vazio ou excedeu o limite de 8 MB.")
        info = {
            "image_width": width, "image_height": height,
            "logical_width": (self._logical_size or (width, height))[0],
            "logical_height": (self._logical_size or (width, height))[1],
        }
        return "data:image/jpeg;base64," + base64.b64encode(image).decode("ascii"), info

    def capture(self) -> tuple[str, dict[str, int]]:
        with self._lock:
            try:
                return self._submit(self._capture(), timeout=120)
            except RuntimeError:
                raise
            except Exception as exc:
                raise RuntimeError("Falha ao capturar a tela via portal: " + str(exc)[:500]) from exc

    async def _enable_input(self, *, persistent: bool = False) -> dict[str, int | bool]:
        await self._open_session(with_input=True, persistent=persistent)
        if self._devices & 3 != 3:
            cleanup_error = ""
            if persistent and self._persistence_active:
                try:
                    from .desktop_secrets import clear_restore_token
                    await asyncio.to_thread(clear_restore_token)
                except Exception as exc:
                    cleanup_error = str(exc)[:220]
                finally:
                    self._persistence_active = False
            # Always close the live session even when the keyring is unavailable.
            await self._close_session()
            detail = (
                " Não consegui remover o token do cofre: " + cleanup_error
                if cleanup_error else ""
            )
            raise RuntimeError(
                "O portal não concedeu teclado e ponteiro. Sem os dois dispositivos, "
                "a sessão é encerrada e a autorização persistente fica desativada."
                + detail
            )
        return {
            "logical_width": (self._logical_size or (960, 540))[0],
            "logical_height": (self._logical_size or (960, 540))[1],
            "image_width": (self._image_size or (960, 540))[0],
            "image_height": (self._image_size or (960, 540))[1],
            "persistence_granted": self._persistence_active,
        }

    def enable_input(self, *, persistent: bool = False) -> dict[str, int | bool]:
        with self._lock:
            try:
                return self._submit(self._enable_input(persistent=persistent), timeout=120)
            except RuntimeError:
                raise
            except Exception as exc:
                raise RuntimeError("Não consegui ativar o controle pelo portal: " + str(exc)[:500]) from exc

    async def _notify(self, member: str, signature: str, body: list[Any]) -> None:
        assert self._session_handle
        await self._connect()
        reply = await self._bus.call(self._Message(
            destination=PORTAL_BUS, path=PORTAL_PATH, interface=REMOTE_DESKTOP,
            member=member, signature=signature, body=[self._session_handle, {}, *body],
        ))
        if reply.message_type == self._MessageType.ERROR:
            raise RuntimeError(str(reply.body[0] if reply.body else reply.error_name))

    async def _control(self, action: str, x: int, y: int, key: str, scroll_y: int) -> str:
        if not self._session_handle or self._session_kind != "remote" or self._devices & 3 != 3:
            raise RuntimeError("Controle visual não autorizado. Ative /controle-visual on e aceite o diálogo do KDE.")
        if self._stream_id is None or self._image_size is None or self._logical_size is None:
            raise RuntimeError("A sessão não possui dimensões de tela válidas.")
        image_width, image_height = self._image_size
        logical_width, logical_height = self._logical_size
        if action in {"click", "double_click", "right_click", "scroll"}:
            if not 0 <= x < image_width or not 0 <= y < image_height:
                raise ValueError(
                    f"As coordenadas precisam estar dentro do último quadro ({image_width}×{image_height})."
                )
            logical_x = x * logical_width / image_width
            logical_y = y * logical_height / image_height
            await self._notify(
                "NotifyPointerMotionAbsolute", "udd",
                [self._stream_id, logical_x, logical_y],
            )
        if action in BUTTONS:
            button = BUTTONS[action]
            await self._notify("NotifyPointerButton", "iu", [button, 1])
            await asyncio.sleep(0.06)
            await self._notify("NotifyPointerButton", "iu", [button, 0])
            if action == "double_click":
                await asyncio.sleep(0.08)
                await self._notify("NotifyPointerButton", "iu", [button, 1])
                await asyncio.sleep(0.06)
                await self._notify("NotifyPointerButton", "iu", [button, 0])
            return f"Ação visual executada: {action} em ({x}, {y}) no último quadro."
        if action == "scroll":
            if isinstance(scroll_y, bool) or not -600 <= scroll_y <= 600 or scroll_y == 0:
                raise ValueError("scroll_y deve ficar entre -600 e 600 e não pode ser zero.")
            await self._notify("NotifyPointerAxisDiscrete", "ui", [0, int(scroll_y)])
            return f"Rolagem vertical executada em ({x}, {y})."
        if action == "press_key":
            modifiers, keysym = normalize_key(key)
            for modifier in modifiers:
                await self._notify("NotifyKeyboardKeysym", "iu", [modifier, 1])
            await self._notify("NotifyKeyboardKeysym", "iu", [keysym, 1])
            await asyncio.sleep(0.04)
            await self._notify("NotifyKeyboardKeysym", "iu", [keysym, 0])
            for modifier in reversed(modifiers):
                await self._notify("NotifyKeyboardKeysym", "iu", [modifier, 0])
            return f"Atalho permitido enviado: {key.strip().upper()}."
        raise ValueError("Ação visual não permitida.")

    async def _disable_input(self) -> None:
        if self._session_kind == "remote":
            await self._close_session()

    def disable_input(self) -> None:
        with self._lock:
            if self._loop is not None:
                self._submit(self._disable_input(), timeout=10)

    def control(
        self, action: str, *, x: int = 0, y: int = 0,
        key: str = "", scroll_y: int = 0,
    ) -> str:
        with self._lock:
            try:
                return self._submit(
                    self._control(action, x, y, key, scroll_y), timeout=15
                )
            except (RuntimeError, ValueError):
                raise
            except Exception as exc:
                raise RuntimeError("Falha no controle visual do desktop: " + str(exc)[:400]) from exc

    async def _close(self) -> None:
        await self._close_session()
        if self._bus is not None:
            try:
                await self._bus.call(self._Message(
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member="RemoveMatch",
                    signature="s",
                    body=[self._response_match_rule],
                ))
            except Exception:
                pass
            try:
                if self._handler:
                    self._bus.remove_message_handler(self._handler)
                self._bus.disconnect()
            except Exception:
                pass
            self._bus = None
            self._handler = None

    def close(self) -> None:
        with self._lock:
            if self._loop is None:
                return
            try:
                self._submit(self._close(), timeout=10)
            except Exception:
                pass
            loop = self._loop
            thread = self._thread
            if loop and loop.is_running():
                loop.call_soon_threadsafe(loop.stop)
            if thread and thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=3)
            self._loop = None
            self._thread = None
            self._ready.clear()
