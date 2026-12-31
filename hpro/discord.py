"""A mesma conversa do Telegram, no privado do Discord, por um robô dela (RN-168).

O hPRO entra como o robô, com a chave dele: não precisa de outro programa aberto. Só fala com a dona do robô, que o
próprio Discord diz quem é, e só ouve o privado dela: o que é escrito no servidor nem chega aqui."""
from __future__ import annotations

import html
import json
import os
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__, calibration, vault
from .files import read_text
from .gateway import Closed, Gateway
from .line import Line
from .messenger import Messenger, MessengerError, Said, cut, form

API = "https://discord.com/api/v10"
VAULT = "hPRO: robô do Discord"   # o nome da chave no Gerenciador de Credenciais
ROWS, IN_ROW = 5, 5               # botões que cabem num painel do Discord
_KEY = re.compile(r"(?<![\w-])[\w-]{23,30}\.[\w-]{6,7}\.[\w-]{27,50}(?![\w-])")
GREEN, YELLOW, RED, BLUE = 0x57F287, 0xFEE75C, 0xED4245, 0x5865F2

# o que o robô precisa poder no servidor
SEE, WRITE, EMBED, ATTACH, HISTORY, CHANNELS, ADMIN = 1 << 10, 1 << 11, 1 << 14, 1 << 15, 1 << 16, 1 << 4, 1 << 3
IN_CHANNEL = SEE | WRITE | EMBED | ATTACH | HISTORY
CATEGORY = "🎮 hPRO"
BOARD = {"raros": ("✨-raros", "Shinies e formas raras, com a foto da batalha"),
         "capturas": ("🎉-capturas", "Tudo o que foi capturado"),
         "avisos": ("🔔-avisos", "Quando a caça parou ou precisou de você"),
         "sessoes": ("📊-sessões", "O resumo de cada sessão de caça")}
SILENT = 1 << 12                  # aparece no canal sem tocar o celular
ANSWERS = [[("▶ Continuar", "d:controle:continuar"), ("⏹ Parar", "d:controle:parar")],
           [("📊 Caça", "p:caca"), ("🎮 Controle", "p:controle")]]          # embaixo de cada aviso que pede algo dela


class DiscordError(MessengerError):
    pass


class NotAllowed(DiscordError):
    """Falta uma permissão que só ela pode dar, na página `url` do Discord."""

    def __init__(self, text: str, url: str):
        super().__init__(text, 403)
        self.url = url


def find_key(text: str) -> str:
    """A chave no meio do que ela colou, ou no arquivo de outro programa; '' se não há."""
    m = _KEY.search(text)
    return m[0] if m else ""


def keys_here(folder: Path) -> list[str]:
    """As chaves do robô que já estão neste PC: no Windows (variável ou credencial) e na pasta dele (.env). Só lê."""
    found = [os.environ.get("DISCORD_BOT_TOKEN", ""), *vault.named("herazinha"), *vault.named("DISCORD_BOT_TOKEN")]
    try:
        found.append(read_text(Path(folder) / ".env"))
    except (OSError, ValueError):
        pass
    return list(dict.fromkeys(filter(None, map(find_key, found))))


class Discord(Messenger):
    name = "Discord"
    keeps_menu = True

    def __init__(self, trace=print, opener=None, path: Path | None = None, gateway=Gateway, vault=vault):
        self.trace = trace
        self._open, self._gateway, self._vault = opener or Line().open, gateway, vault       # injetáveis nos testes
        self.path = path or calibration.CALIB_DIR / "discord.dat"
        self._line: Gateway | None = None
        self._hello = ""
        self._showing = threading.RLock()                    # um painel de cada vez: só há um menu
        self._taps: dict[int, int] = {}                      # mensagem do servidor em que ela tocou: o canal dela
        self._last = 0                                       # a última mensagem dela que já foi entregue
        self._clear()
        self._recall(self._take)

    def _clear(self) -> None:
        self.key, self.chat, self.owner, self.me, self.robot, self.her = "", 0, 0, 0, "", ""
        self.tidied = False                                  # já tirou do privado o que as versões antigas deixaram
        self.menu = 0                                        # a mensagem do menu, a última do privado
        self.greeted, self.server, self.channels = "", "", {}        # `channels`: os do servidor {raros: número}

    def _take(self, raw: dict) -> None:
        key = self._vault.read(VAULT)
        if not key:
            raise KeyError(VAULT)
        self.chat, self.owner, self.me = int(raw["chat"]), int(raw["owner"]), int(raw["me"])
        self.robot, self.her, self.greeted = str(raw["robot"]), str(raw["her"]), str(raw.get("greeted", ""))
        self.server, self.channels = str(raw.get("server", "")), {k: int(v) for k, v in raw["channels"].items()}
        self.menu, self.tidied, self.key = int(raw.get("menu", 0)), bool(raw.get("tidied")), key

    def _save(self) -> None:
        self._keep({"chat": self.chat, "owner": self.owner, "me": self.me, "robot": self.robot, "her": self.her,
                    "greeted": self.greeted, "server": self.server, "channels": self.channels,
                    "menu": self.menu, "tidied": self.tidied})

    @property
    def ready(self) -> bool:
        return bool(self.key and self.chat)

    # ------------------------------------------------------------ ligar
    def connect(self, key: str, hello: str) -> None:
        """Confere a chave, acha a dona do robô e manda `hello` no privado dela. Só guarda se a mensagem chegou."""
        key = find_key(key)
        if not key:
            raise DiscordError("isso não parece a chave de um robô do Discord")
        app = self._call("GET", "/oauth2/applications/@me", key=key)
        owner = app.get("owner") or {}
        if team := app.get("team"):
            owner = next((m["user"] for m in team["members"] if m["user"]["id"] == team["owner_user_id"]), {})
        if not owner.get("id"):
            raise DiscordError("o Discord não disse de quem é o robô")
        chat = self._call("POST", "/users/@me/channels", {"recipient_id": owner["id"]}, key=key)["id"]
        self._call("POST", f"/channels/{chat}/messages", _plain(hello), key=key)
        if not self._vault.write(VAULT, key):
            raise DiscordError("o Windows não guardou a chave: tente de novo")
        me = app.get("bot") or app
        self._clear()
        self.chat, self.owner, self.me = int(chat), int(owner["id"]), int(me["id"])
        self.robot, self.her = me.get("username") or app.get("name", ""), owner.get("username", "")
        self.key = key
        self._save()

    def connect_any(self, keys: list[str], hello: str) -> None:
        """Tenta as chaves que já estão no PC, até uma valer: a mais antiga pode ter sido trocada."""
        if not keys:
            raise DiscordError("não achei a chave do robô neste PC: cole ela no campo abaixo")
        for i, key in enumerate(keys, 1):
            try:
                return self.connect(key, hello)
            except DiscordError as e:
                if e.code != 401:
                    raise
                if i == len(keys):
                    raise DiscordError("a chave que está no PC já foi trocada: no site do Discord, clique em Reset "
                                       "Token e cole a nova no campo abaixo", 401) from None

    def forget(self) -> None:
        self._clear()                                        # quem escuta percebe e fecha a ligação
        self._vault.delete(VAULT)
        self.path.unlink(missing_ok=True)

    # ------------------------------------------------------------ avisar
    def _post_url(self, to: str = "") -> str:
        if not self.ready:
            raise DiscordError("o Discord ainda não está ligado")
        return f"/channels/{self.channels[to] if to else self.chat}/messages"

    def send(self, text: str, to: str = "", quiet: bool = False, buttons: bool = False) -> None:
        """Manda agora, no privado ou num canal do servidor. DiscordError se não der."""
        self._rang(self._call("POST", self._post_url(to), _card(text, to, quiet) if to else _plain(text, buttons)),
                   _calls_all(text, to, quiet))

    def send_photo(self, jpg: bytes, caption: str, to: str = "", quiet: bool = False,
                   buttons: bool = False) -> None:
        card = _card(caption, to, quiet, True) if to else _plain(caption, buttons)
        self._rang(self._call("POST", self._post_url(to), card, photo=jpg, limit=60), _calls_all(caption, to, quiet))

    def _rang(self, sent: dict, wanted: bool) -> None:
        """O Discord aceita a mensagem mesmo quando o robô não pode chamar todo mundo: aí o @everyone não toca."""
        if wanted and sent.get("mention_everyone") is False:
            self.trace("⚠ Discord: o @everyone não tocou: no servidor, dê ao robô a permissão “Mencionar @everyone”")

    def pin(self, where: str, text: str, photo: bytes | None = None, quiet: bool = False) -> None:
        """Deixa no canal do servidor, se ela criou os canais. `text` em HTML, como nos painéis."""
        if self.ready and where in self.channels:
            threading.Thread(target=self._pin, args=(where, text, photo, quiet), daemon=True, name="hpro-canal").start()

    def _pin(self, where: str, text: str, photo: bytes | None, quiet: bool) -> None:
        """Se o canal foi apagado, um aviso que ela precisa ver vai para o privado."""
        if not self._post(text, photo, to=where, quiet=quiet) and where in ("raros", "avisos") and not quiet:
            self._post(html.unescape(text), photo, buttons=where == "avisos")

    # ------------------------------------------------------------ os canais no servidor dela
    def make_channels(self, server: str = "") -> str:
        """Cria a categoria que só ela e o robô veem, ou acha a que já existe. Devolve o nome do servidor."""
        hers = [g for g in self._call("GET", "/users/@me/guilds")
                if int(self._call("GET", f"/guilds/{g['id']}")["owner_id"]) == self.owner]
        if server and len(hers) > 1:
            hers = [g for g in hers if server.lower() in g["name"].lower()]
        if len(hers) != 1:
            raise DiscordError("há mais de um servidor seu com o robô: escreva o nome de um deles" if hers else
                               f"não achei um servidor seu{f' chamado {server}' * bool(server)} com o robô dentro")
        guild, can = hers[0], int(hers[0]["permissions"])
        need = IN_CHANNEL | CHANNELS
        if not can & ADMIN and can & need != need:
            raise NotAllowed(f"o robô ainda não pode criar canais no {guild['name']}: autorize na página que abriu",
                             f"https://discord.com/oauth2/authorize?client_id={self.me}&scope=bot+applications.commands"
                             f"&permissions={can | need}&guild_id={guild['id']}&disable_guild_select=true")
        there = self._call("GET", f"/guilds/{guild['id']}/channels")
        only = [{"id": guild["id"], "type": 0, "deny": str(SEE)},
                *({"id": str(who), "type": 1, "allow": str(IN_CHANNEL)} for who in (self.me, self.owner))]

        def private(c: dict) -> bool:
            who = {str(o["id"]): int(o.get("deny") or 0) for o in c.get("permission_overwrites") or []}
            return bool(who.get(str(guild["id"]), 0) & SEE) and set(who) <= {str(o["id"]) for o in only}

        def channel(name: str, kind: int, **more) -> int:
            old = next((c for c in there if c["name"] == name and c["type"] == kind
                        and str(c.get("parent_id") or "") == more.get("parent_id", "") and private(c)), None)
            new = {"name": name, "type": kind, "permission_overwrites": only, **more}
            return int((old or self._call("POST", f"/guilds/{guild['id']}/channels", new))["id"])
        group = channel(CATEGORY, 4)
        self.channels = {k: channel(name, 0, parent_id=str(group), topic=topic) for k, (name, topic) in BOARD.items()}
        self.server = guild["name"]
        self._save()
        return self.server

    def show(self, text: str, buttons: list[list[tuple[str, str]]], at: int = 0, panel: bool = False) -> int:
        """Troca o que está na mensagem `at`; se ela sumiu, manda outra. Devolve o número dela.

        `panel`: há um só no privado, sempre embaixo. Num aviso do servidor, a resposta fica no próprio aviso."""
        url, page = self._post_url(), {"embeds": [{"description": markdown(cut(text))[:4096], "color": _color(text)}],
                                       "components": _rows(buttons)}
        with self._showing:
            if at in self._taps:
                self._call("PATCH", f"/channels/{self._taps[at]}/messages/{at}", page)
                return at
            if panel and at and self.menu and at != self.menu:       # tocou num botão mais acima: ele já serviu
                self._quietly("PATCH", f"{url}/{at}", {"components": []})
                at = self.menu
            if not at or not self._changed(f"{url}/{at}", page):
                at = int(self._call("POST", url, page)["id"])
            if panel and self._hello:
                self.greeted, self._hello = self._hello, ""
                self._save()
            if panel and at != self.menu:
                old, self.menu = self.menu, at
                self._save()
                if old:
                    self._quietly("DELETE", f"{url}/{old}")
            if panel and not self.tidied:
                self._tidy()
            return at

    def _tidy(self) -> None:
        """Uma vez só: até a 1.28 os avisos de raro e os menus se acumulavam no privado. Só apaga o que ela não perde:
        os avisos que já estão nos canais e os menus velhos. Nada que ela tenha escrito."""
        try:
            said = self._call("GET", f"{self._post_url()}?limit=100")
        except DiscordError:
            return                                           # tenta no próximo painel
        for m in said:
            told = str(m.get("content")).startswith(("✨ Apareceu", "🎉 ", "⚔ "))
            old = m.get("components") or self.channels and told
            if int(m["author"]["id"]) == self.me and int(m["id"]) != self.menu and old:
                self._quietly("DELETE", f"{self._post_url()}/{m['id']}")
        self.tidied = True
        self._save()

    def _changed(self, url: str, page: dict) -> bool:
        try:
            self._call("PATCH", url, page)
            return True
        except DiscordError as e:
            if e.code not in (400, 404):
                raise
            return False

    def _quietly(self, *call) -> None:
        """Arrumação: se não der (ela já apagou, a internet piscou), não faz falta."""
        try:
            self._call(*call)
        except DiscordError:
            pass

    # ------------------------------------------------------------ ouvir
    def hear(self, after: int, wait: int = 0) -> tuple[int, list[Said]]:
        """O que ela escreveu ou tocou. `wait` 0: entra agora, e o que vier é o que ficou esperando.

        Com a ligação caída dá DiscordError; quem escuta chama de novo com `wait` 0. `after` é do Telegram: aqui o
        Discord entrega cada coisa uma vez só."""
        key = self.key
        try:
            if not wait or self._line is None:
                self._hang_up()
                self._line = self._gateway(key)
                said = self._unanswered()
            else:
                said = [s for kind, d in self._line.events(wait) if (s := self._hers(kind, d))]
        except Closed as e:
            self._hang_up()
            raise DiscordError("a chave não vale: ligue de novo" if e.code == 4004 else
                               "a ligação com o Discord caiu") from None
        except (OSError, ValueError, KeyError):
            self._hang_up()
            raise DiscordError("não consegui falar com o Discord: confira a internet") from None
        except DiscordError:
            self._hang_up()
            raise
        if key == self.key:
            return after, said
        self._hang_up()
        return 0, []

    def rest(self) -> None:
        self._hang_up()

    def _hang_up(self) -> None:
        if self._line:
            self._line.close()
            self._line = None

    def _unanswered(self) -> list[Said]:
        """A última mensagem da conversa, se é dela: ninguém respondeu."""
        for m in self._call("GET", f"{self._post_url()}?limit=1"):
            return list(filter(None, [self._written(m)]))
        return []

    def _written(self, m: dict) -> Said | None:
        if int((m.get("author") or {}).get("id", 0)) != self.owner or int(m["id"]) <= self._last:
            return None
        self._last = int(m["id"])
        return Said(m["content"][:500]) if m.get("content") else None

    def _hers(self, kind: str, d: dict) -> Said | None:
        """Só o que é dela: o que escreve no privado e os botões em que toca, ali e nos avisos do servidor. O resto é
        jogado fora sem resposta."""
        where = int(d.get("channel_id") or 0)
        if kind == "MESSAGE_CREATE" and where == self.chat:
            return self._written(d)
        who = d.get("user") or (d.get("member") or {}).get("user") or {}
        if kind != "INTERACTION_CREATE" or int(who.get("id", 0)) != self.owner:
            return None
        if where in self.channels.values() and d.get("type") == 3:
            self._taps[int(d["message"]["id"])] = where
        elif where != self.chat:
            return None
        if d.get("type") == 3:                               # um botão: o Discord quer resposta em 3 s
            self._soon(d, {"type": 6})
            return Said(tap=str(d["data"]["custom_id"]), message=int(d["message"]["id"]))
        if d.get("type") == 2:                               # um “/comando” do menu do Discord: é da parte de música
            self._soon(d, {"type": 4, "data": {"content": "Aqui é só o hPRO. Escreva **menu**, sem a barra."}})
        return None

    def _soon(self, d: dict, answer: dict) -> None:
        def go():
            try:
                self._call("POST", f"/interactions/{d['id']}/{d['token']}/callback", answer)
            except DiscordError as e:
                self.trace(f"⚠ Discord: o botão ficou sem resposta: {e}")
        threading.Thread(target=go, daemon=True, name="hpro-botao").start()

    def seen(self, tap: str) -> None:
        """O toque já foi respondido quando chegou."""

    def greet(self, version: str, _text: str, _buttons, _commands) -> None:
        """Uma vez por versão; quem diz isso é o menu novo. Os “/comandos” do robô são da parte de música: não mexo."""
        self._hello = version                                # só vale quando o menu chegar (`show`)

    # ------------------------------------------------------------ por dentro
    def _call(self, method: str, path: str, data: dict | None = None, key: str = "", photo: bytes = b"",
              limit: int = 20):
        """Nenhum erro sai daqui com a chave nem com o endereço."""
        body, kind = json.dumps(data).encode() if data is not None else None, "application/json"
        if photo:
            body, kind = form({"payload_json": json.dumps(data)}, "files[0]", photo)
        req = urllib.request.Request(API + path, body, {
            "Content-Type": kind, "Authorization": f"Bot {key or self.key}",
            "User-Agent": f"DiscordBot (https://github.com/heraoliveira/hPRO, {__version__})"}, method=method)
        try:
            with self._open(req, timeout=limit) as r:
                code, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            code, raw = e.code, e.read()
        except (OSError, ValueError):
            raise DiscordError("não consegui falar com o Discord: confira a internet") from None
        try:
            said = json.loads(raw) if raw else {}
        except ValueError:
            said = {}
        if code < 300:
            return said
        said = said if isinstance(said, dict) else {}
        why = {401: "a chave não vale: ligue de novo",
               403: "o robô não consegue te escrever: confira se ele está no seu servidor e se você aceita mensagens "
                    "diretas de quem está lá",
               404: "a conversa ou a mensagem não existe mais"}
        raise DiscordError(why.get(code, f"o Discord recusou (erro {code})"), code, float(said.get("retry_after", 0)),
                           str(said.get("message", "")))


def _plain(text: str, buttons: bool = False) -> dict:
    return {"content": text[:1900], "allowed_mentions": {"parse": []}, "components": _rows(ANSWERS) if buttons else []}


def _calls_all(text: str, to: str, quiet: bool) -> bool:
    """Só o raro capturado chama com @everyone: não o que apareceu, nem com os avisos de raro desligados."""
    return to == "raros" and not quiet and text.startswith("🎉")


def _card(text: str, to: str, quiet: bool, photo: bool = False) -> dict:
    """Uma mensagem de canal. A primeira linha vai como texto: é o que o celular mostra na notificação."""
    first, _, rest = markdown(cut(text)).partition("\n")
    card = {"description": rest.strip()[:4096], "color": _color(text)}
    if photo:
        card["image"] = {"url": "attachment://batalha.jpg"}
    plain = _plain(first)
    if _calls_all(text, to, quiet):
        plain = {**plain, "content": f"@everyone {plain['content']}", "allowed_mentions": {"parse": ["everyone"]}}
    return {**plain, "embeds": [card] if rest.strip() or photo else [], "flags": SILENT * quiet,
            "components": _rows(ANSWERS) if to == "avisos" else []}


def markdown(text: str) -> str:
    """Do HTML dos painéis para o jeito do Discord. O que veio de fora (nomes, registro) não vira formatação."""
    out, pre = [], False
    for part in re.split(r"(</?(?:b|pre)>)", text):
        if part in ("<b>", "</b>"):
            out.append("**")
        elif part in ("<pre>", "</pre>"):
            pre = part == "<pre>"
            out.append("```\n" if pre else "\n```")
        else:
            part = html.unescape(part)
            out.append(part.replace("`", "'") if pre else
                       re.sub(r"(?m)([\\*_~`|\[\]<]|^[#>-])", r"\\\1", part))
    return "".join(out)


def _color(text: str) -> int:
    for mark, color in (("🔴 <b>", RED), ("⏸ <b>", YELLOW), ("🟢", GREEN)):
        if mark in text:
            return color
    return BLUE


def _style(what: str) -> int:
    """Cinza abre painel, azul faz, verde confirma, vermelho para."""
    return 4 if what.endswith(":parar") else {"d": 1, "y": 3}.get(what[:1], 2)


def _rows(buttons: list[list[tuple[str, str]]]) -> list[dict]:
    """As fileiras de botões; se são mais que as do Discord, as menores se juntam às vizinhas."""
    rows = [list(row) for row in buttons if row]
    while len(rows) > ROWS:
        i = min(range(len(rows) - 1), key=lambda i: (len(rows[i]) + len(rows[i + 1]), i))
        rows[i:i + 2] = [rows[i] + rows[i + 1]]
    return [{"type": 1, "components": [{"type": 2, "style": _style(what), "label": label[:80], "custom_id": what[:100]}
                                       for label, what in row[:IN_ROW]]} for row in rows]
