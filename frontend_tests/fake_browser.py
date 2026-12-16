"""A pure-Python stand-in for the Brython ``browser`` package.

Registers fake ``browser`` / ``browser.local_storage`` modules in
``sys.modules`` so the real frontend modules (``utils``, ``auth``,
``user_admin``, ``game_night`` …) import unchanged under CPython.

Design constraints (mirroring how Brython is used by this app):

* ``document``, ``window``, ``ajax``, ``timer`` and ``storage`` are
  singletons — frontend modules bind the objects at import time, so the
  fakes are reset in place between tests, never swapped.
* Setting ``element.innerHTML`` PARSES the string into real fake elements,
  because the components build HTML with f-strings and then query/bind
  into it (``document.get``/``document.select`` after ``innerHTML``).
* Ajax requests are recorded on ``send()`` and responses are fired
  synchronously by the tests (``complete``/``error`` callbacks, matching
  the app's ``req.bind("complete", cb)`` idiom).

Project policy: no module-level functions — everything callable is a
method on one of these classes.
"""

import base64
import html as html_module
import sys
import types
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser


class FakeStyle:
    """``element.style`` — any CSS property can be read/written; unset reads ""."""

    def __init__(self):
        object.__setattr__(self, "_props", {})

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self._props.get(name, "")

    def __setattr__(self, name, value):
        self._props[name] = value


class FakeClassList:
    """``element.classList`` — add/remove/contains backed by the class attr."""

    def __init__(self, element):
        self._element = element

    def _tokens(self):
        return (self._element.attrs.get("class") or "").split()

    def add(self, *names):
        tokens = self._tokens()
        for name in names:
            if name not in tokens:
                tokens.append(name)
        self._element.attrs["class"] = " ".join(tokens)

    def remove(self, *names):
        tokens = [t for t in self._tokens() if t not in names]
        self._element.attrs["class"] = " ".join(tokens)

    def contains(self, name):
        return name in self._tokens()

    def toggle(self, name):
        if self.contains(name):
            self.remove(name)
        else:
            self.add(name)


class FakeElement:
    """A parsed DOM node with the subset of Brython's Element API the app uses."""

    VOID_TAGS = {"input", "img", "br", "hr", "meta", "link", "area", "base"}

    def __init__(self, tag, attrs=None):
        self.tag = (tag or "").lower()
        self.attrs = dict(attrs or {})
        self.attrs.setdefault("class", "")
        self.children = []  # FakeElement or str (text node)
        self.parent = None
        self.style = FakeStyle()
        self.classList = FakeClassList(self)
        self._handlers = {}
        # JS-ish properties seeded from markup attributes.
        self.value = self.attrs.get("value", "") if self.tag in ("input", "select", "textarea", "option") else ""
        self.checked = "checked" in self.attrs
        self.disabled = "disabled" in self.attrs
        self.indeterminate = False
        self.files = []
        self.reset_calls = 0

    # -- identity helpers -------------------------------------------------

    @property
    def id(self):
        return self.attrs.get("id", "")

    @property
    def tagName(self):
        return self.tag.upper()

    def has_class(self, name):
        return name in (self.attrs.get("class") or "").split()

    # -- content ----------------------------------------------------------

    @property
    def className(self):
        return self.attrs.get("class", "")

    @className.setter
    def className(self, value):
        self.attrs["class"] = value or ""

    @property
    def textContent(self):
        return "".join(
            child if isinstance(child, str) else child.textContent for child in self.children
        )

    @textContent.setter
    def textContent(self, value):
        self.children = [str(value)]

    # Brython maps element.text to the text content as well.
    @property
    def text(self):
        return self.textContent

    @text.setter
    def text(self, value):
        self.textContent = value

    @property
    def innerHTML(self):
        return self.serialize()

    @innerHTML.setter
    def innerHTML(self, value):
        self.children = HtmlParser.parse_fragment(str(value))
        for child in self.children:
            if isinstance(child, FakeElement):
                child.parent = self

    @property
    def src(self):
        return self.attrs.get("src", "")

    @src.setter
    def src(self, value):
        self.attrs["src"] = value

    @property
    def href(self):
        return self.attrs.get("href", "")

    @href.setter
    def href(self, value):
        self.attrs["href"] = value

    def serialize(self):
        out = []
        for child in self.children:
            if isinstance(child, str):
                out.append(html_module.escape(child))
            else:
                attr_parts = []
                for name, value in child.attrs.items():
                    if value is None:
                        attr_parts.append(f" {name}")  # boolean attribute
                    elif value != "":
                        attr_parts.append(f' {name}="{html_module.escape(str(value))}"')
                attrs = "".join(attr_parts)
                if child.tag in FakeElement.VOID_TAGS:
                    out.append(f"<{child.tag}{attrs}>")
                else:
                    out.append(f"<{child.tag}{attrs}>{child.serialize()}</{child.tag}>")
        return "".join(out)

    # -- attributes -------------------------------------------------------

    def getAttribute(self, name):
        return self.attrs.get(name, None)

    def setAttribute(self, name, value):
        self.attrs[name] = value
        if name in ("value", "checked", "disabled"):
            setattr(self, name, value)

    def removeAttribute(self, name):
        self.attrs.pop(name, None)
        if name == "data-game-id":
            pass  # vote_mixin only needs the attribute gone

    # -- tree -------------------------------------------------------------

    def append(self, child):
        child.parent = self
        self.children.append(child)

    appendChild = append

    def __le__(self, child):
        """Brython's ``element <= child`` appends; accepts elements or markup."""
        if isinstance(child, FakeElement):
            self.append(child)
        else:
            for node in HtmlParser.parse_fragment(str(child)):
                if isinstance(node, FakeElement):
                    self.append(node)
        return self

    def remove(self):
        if self.parent is not None:
            self.parent.children = [c for c in self.parent.children if c is not self]
            self.parent = None

    def insertAdjacentHTML(self, position, markup):
        nodes = HtmlParser.parse_fragment(str(markup))
        for node in nodes:
            if isinstance(node, FakeElement):
                node.parent = self
        if position == "afterbegin":
            self.children = nodes + self.children
        elif position == "beforeend":
            self.children = self.children + nodes
        else:
            raise ValueError(f"unsupported insertAdjacentHTML position: {position}")

    # -- forms ------------------------------------------------------------

    def reset(self):
        self.reset_calls += 1
        for node in self.descendants():
            if node.tag in ("input", "select", "textarea"):
                node.value = node.attrs.get("value", "")
                node.checked = "checked" in node.attrs

    # -- events -----------------------------------------------------------

    def bind(self, event, handler):
        self._handlers.setdefault(event, []).append(handler)

    def handlers_for(self, event):
        return list(self._handlers.get(event, []))

    def descendants(self):
        out = []
        for child in self.children:
            if isinstance(child, FakeElement):
                out.append(child)
                out.extend(child.descendants())
        return out

    def _find_all(self, selector):
        compound_chains = Selector.compile(selector)
        return [el for el in self.descendants() if Selector.matches_any(el, compound_chains)]

    def select(self, selector):
        return self._find_all(selector)

    get = select

    def querySelector(self, selector):
        found = self._find_all(selector)
        return found[0] if found else None


class Selector:
    """Tiny CSS-subset engine: descendant chains of ``tag``, ``.class``,
    ``#id``, ``[attr]``, ``[attr='value']`` compounds plus ``:checked``."""

    @staticmethod
    def compile(selector):
        return [Selector._compile_chain(part.strip()) for part in selector.split(",") if part.strip()]

    @staticmethod
    def _compile_chain(chain):
        return [Selector._compile_compound(part) for part in chain.split() if part]

    @staticmethod
    def _compile_compound(text):
        compound = {"tag": None, "classes": [], "id": None, "attrs": [], "pseudos": []}
        i = 0
        while i < len(text):
            ch = text[i]
            if ch == ".":
                end = i + 1
                while end < len(text) and text[end] not in ".#:[":
                    end += 1
                compound["classes"].append(text[i + 1 : end])
                i = end
            elif ch == "#":
                end = i + 1
                while end < len(text) and text[end] not in ".#:[":
                    end += 1
                compound["id"] = text[i + 1 : end]
                i = end
            elif ch == "[":
                end = text.index("]", i)
                body = text[i + 1 : end]
                if "=" in body:
                    name, value = body.split("=", 1)
                    compound["attrs"].append((name.strip(), value.strip().strip("'\"")))
                else:
                    compound["attrs"].append((body.strip(), None))
                i = end + 1
            elif ch == ":":
                end = i + 1
                while end < len(text) and text[end] not in ".#:[":
                    end += 1
                compound["pseudos"].append(text[i + 1 : end])
                i = end
            else:
                end = i
                while end < len(text) and text[end] not in ".#:[":
                    end += 1
                compound["tag"] = text[i:end].lower()
                i = end
        return compound

    @staticmethod
    def _matches_compound(element, compound):
        if compound["tag"] and element.tag != compound["tag"]:
            return False
        if compound["id"] and element.attrs.get("id") != compound["id"]:
            return False
        for cls in compound["classes"]:
            if not element.has_class(cls):
                return False
        for name, value in compound["attrs"]:
            if name not in element.attrs:
                return False
            if value is not None and str(element.attrs[name]) != value:
                return False
        for pseudo in compound["pseudos"]:
            if pseudo == "checked":
                if not element.checked:
                    return False
            elif pseudo == "disabled":
                if not element.disabled:
                    return False
            else:
                return False  # unknown pseudo never matches
        return True

    @staticmethod
    def _matches_chain(element, chain):
        if not Selector._matches_compound(element, chain[-1]):
            return False
        remaining = chain[:-1]
        node = element.parent
        while remaining and node is not None:
            if Selector._matches_compound(node, remaining[-1]):
                remaining = remaining[:-1]
            node = node.parent
        return not remaining

    @staticmethod
    def matches_any(element, compiled_chains):
        return any(Selector._matches_chain(element, chain) for chain in compiled_chains)


class HtmlParser:
    """Parses an HTML fragment into FakeElements (stdlib only)."""

    @staticmethod
    def parse_fragment(markup):
        parser = _Builder()
        parser.feed(markup)
        parser.close()
        nodes = parser.root_children()
        for node in nodes:
            if isinstance(node, FakeElement):
                HtmlParser._sync_select_values(node)
        return nodes

    @staticmethod
    def _sync_select_values(element):
        # Brython's ``select.value`` reflects the <option selected>, not a
        # value attribute on the <select> itself.
        if element.tag == "select" and "value" not in element.attrs:
            for option in element.descendants():
                if option.tag == "option" and "selected" in option.attrs:
                    element.value = option.attrs.get("value", "")
                    break
        for child in element.children:
            if isinstance(child, FakeElement):
                HtmlParser._sync_select_values(child)


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []  # open FakeElements
        self.top = []  # finished top-level children

    def root_children(self):
        return self.top

    def _append(self, element):
        if self.stack:
            self.stack[-1].append(element)
        else:
            element.parent = None
            self.top.append(element)

    def handle_starttag(self, tag, attrs):
        element = FakeElement(tag, dict(attrs))
        self._append(element)
        if tag.lower() not in FakeElement.VOID_TAGS:
            self.stack.append(element)

    def handle_startendtag(self, tag, attrs):
        self._append(FakeElement(tag, dict(attrs)))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i].tag == tag.lower():
                del self.stack[i:]
                return

    def handle_data(self, data):
        if data and (self.stack or self.top or data.strip()):
            if self.stack:
                self.stack[-1].children.append(data)
            else:
                self.top.append(data)


class FakeDocument:
    """``browser.document`` — a root container with the query API."""

    def __init__(self):
        self.root = FakeElement("html")

    def set_html(self, markup):
        self.root.children = HtmlParser.parse_fragment(str(markup))
        for child in self.root.children:
            if isinstance(child, FakeElement):
                child.parent = self.root

    def reset(self):
        self.set_html("")

    def __getitem__(self, element_id):
        for el in self.root.descendants():
            if el.attrs.get("id") == element_id:
                return el
        return None

    def get(self, selector=None, classname=None, tag=None):
        if selector is None:
            raise ValueError("fake document.get requires a selector")
        return self.root.select(selector)

    def select(self, selector):
        return self.root.select(selector)

    def querySelector(self, selector):
        return self.root.querySelector(selector)

    def createElement(self, tag):
        return FakeElement(tag)


class FakeAjaxRequest:
    """One recorded XHR: bind/open/set_header/send + status/text on respond."""

    def __init__(self, namespace):
        self._ns = namespace
        self.method = None
        self.url = None
        self.async_flag = None
        self.headers = {}
        self.body = None
        self.status = None
        self.text = ""
        self.sent = False
        self._handlers = {}

    def bind(self, event, handler):
        self._handlers.setdefault(event, []).append(handler)

    def open(self, method, url, async_flag=None, *args):
        self.method = method
        self.url = url
        self.async_flag = async_flag

    def set_header(self, name, value):
        self.headers[name] = value

    def send(self, body=None):
        self.body = body
        self.sent = True
        self._ns.sent.append(self)

    def fire(self, event, *args):
        for handler in list(self._handlers.get(event, [])):
            handler(*(args or (self,)))


class FakeAjax:
    """``browser.ajax`` namespace: ``Ajax()`` class-style factory + ``ajax()`` alias."""

    def __init__(self):
        self.sent = []

    def reset(self):
        self.sent.clear()

    def Ajax(self):
        return FakeAjaxRequest(self)

    def ajax(self):
        return FakeAjaxRequest(self)


class FakeStorage(dict):
    """``browser.local_storage.storage`` — dict-like, same object for every test."""


class FakeTimer:
    """``browser.timer`` — records timeouts/intervals; tests fire them."""

    def __init__(self):
        self.timeouts = []  # [(callback, ms, id)]
        self.intervals = []
        self._next_id = 1

    def reset(self):
        self.timeouts = []
        self.intervals = []

    def set_timeout(self, callback, ms):
        handle = self._next_id
        self._next_id += 1
        self.timeouts.append((callback, ms, handle))
        return handle

    def set_interval(self, callback, ms):
        handle = self._next_id
        self._next_id += 1
        self.intervals.append((callback, ms, handle))
        return handle

    def clear_interval(self, handle):
        self.intervals = [row for row in self.intervals if row[2] != handle]

    def clear_timeout(self, handle):
        self.timeouts = [row for row in self.timeouts if row[2] != handle]

    def fire_timeouts(self):
        pending, self.timeouts = self.timeouts, []
        for callback, _ms, _handle in pending:
            callback()


class FakeEvent:
    """``event`` argument for bound handlers: target + preventDefault/stopPropagation."""

    def __init__(self, target=None, detail=None, current_target=None):
        self.target = target
        self.currentTarget = current_target if current_target is not None else target
        self.detail = detail
        self.default_prevented = False
        self.propagation_stopped = False

    def preventDefault(self):
        self.default_prevented = True

    def stopPropagation(self):
        self.propagation_stopped = True


class FakeCustomEvent(FakeEvent):
    def __init__(self, name, detail=None):
        super().__init__(target=None, detail=detail)
        self.name = name


class FakeFile:
    """A file input's ``files[i]``: size/type for validation, data for FileReader."""

    def __init__(self, name, content=b"", content_type="image/png"):
        self.name = name
        self.data = content
        self.size = len(content)
        self.type = content_type


class FakeFileReader:
    """Returned by ``window.eval("new FileReader()")`` (Brython quirk)."""

    def __init__(self):
        self.onload = None
        self.onerror = None
        self.result = None

    def readAsDataURL(self, file_obj):
        encoded = base64.b64encode(getattr(file_obj, "data", b"")).decode("ascii")
        self.result = f"data:{getattr(file_obj, 'type', 'application/octet-stream')};base64,{encoded}"
        if self.onload:
            self.onload(FakeEvent(target=self))


class FakeClipboard:
    def __init__(self):
        self.written = []

    def writeText(self, text):
        self.written.append(text)
        return self


class FakeNavigator:
    def __init__(self):
        self.clipboard = FakeClipboard()


class FakeLocation:
    def __init__(self):
        self.hash = ""
        self.href = "https://app.test/"
        self.search = ""
        self.reloads = 0

    def reload(self):
        self.reloads += 1


class FakeDate:
    """``window.Date`` for the Brython ``Date.new(...)`` idiom.

    JS-style ``getTimezoneOffset`` (UTC minus local, in minutes) so tests
    pick a deterministic offset via ``FakeDate.set_offset``.
    """

    offset_minutes = 0

    @classmethod
    def set_offset(cls, minutes):
        cls.offset_minutes = minutes

    @classmethod
    def new(cls, *args):
        if len(args) == 1 and isinstance(args[0], (int, float)):
            utc = datetime.fromtimestamp(args[0] / 1000, tz=timezone.utc).replace(tzinfo=None)
            local = utc - timedelta(minutes=cls.offset_minutes)
        elif len(args) == 1 and isinstance(args[0], str):
            local = datetime.fromisoformat(args[0])
        else:
            raise ValueError(f"FakeDate.new unsupported args: {args!r}")
        return cls(local)

    def __init__(self, local_naive):
        self.local = local_naive

    def getTimezoneOffset(self):
        return FakeDate.offset_minutes

    def toISOString(self):
        utc = self.local + timedelta(minutes=FakeDate.offset_minutes)
        return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeFormData:
    """``window.FormData`` — games_library uses the Brython constructor idiom
    ``window.FormData.new()`` then ``.append(key, value)``."""

    def __init__(self, *args):
        self.fields = []

    @classmethod
    def new(cls, *args):
        return cls(*args)

    def append(self, name, value):
        self.fields.append((name, value))


class FakeConfig:
    """``window.CONFIG`` — the boot-time base URL injection."""

    def __init__(self, base_url):
        self.BASE_URL = base_url


class FakeHtml:
    """``browser.html`` — constructors returning HTML markup strings that the
    fake DOM's ``<=``/``insertAdjacentHTML`` parse into real nodes."""

    @staticmethod
    def _tag(tag, *children, **kwargs):
        attrs = ""
        for name, value in kwargs.items():
            attrs += ' {}="{}"'.format("class" if name == "Class" else name, value)
        inner = "".join(str(child) for child in children)
        return "<{tag}{attrs}>{inner}</{tag}>".format(tag=tag, attrs=attrs, inner=inner)

    @staticmethod
    def DIV(*children, **kwargs):
        return FakeHtml._tag("div", *children, **kwargs)

    @staticmethod
    def SPAN(*children, **kwargs):
        return FakeHtml._tag("span", *children, **kwargs)


class FakeWindow:
    """``browser.window`` — CONFIG, dialog recording, Date, navigator, eval."""

    def __init__(self, base_url="http://api.test"):
        self.CONFIG = FakeConfig(base_url)
        self.location = FakeLocation()
        self.navigator = FakeNavigator()
        self.Date = FakeDate
        self.FormData = FakeFormData
        self.alerts = []
        self.confirms = []  # scripted results; default True when empty
        self.confirm_messages = []
        self.eval_calls = []
        self.events = []  # dispatched CustomEvents
        self.handlers = {}
        self.scrolls = []
        self.closes = 0

    def reset(self):
        self.location = FakeLocation()
        self.navigator = FakeNavigator()
        self.alerts = []
        self.confirms = []
        self.confirm_messages = []
        self.eval_calls = []
        self.events = []
        self.handlers = {}
        self.scrolls = []
        self.closes = 0

    def alert(self, message):
        self.alerts.append(message)

    def confirm(self, message):
        self.confirm_messages.append(message)
        return self.confirms.pop(0) if self.confirms else True

    def eval(self, expression):
        self.eval_calls.append(expression)
        if "FileReader" in expression:
            return FakeFileReader()
        raise ValueError(f"unsupported window.eval: {expression}")

    def CustomEvent(self, name, detail=None, *args, **kwargs):
        return FakeCustomEvent(name, detail)

    def dispatchEvent(self, event):
        self.events.append(event)

    def bind(self, event, handler):
        self.handlers.setdefault(event, []).append(handler)

    def fire(self, event, fake_event=None):
        for handler in list(self.handlers.get(event, [])):
            handler(fake_event or FakeEvent())

    def scrollTo(self, *args, **kwargs):
        self.scrolls.append((args, kwargs))

    def setTimeout(self, callback, ms=0):
        # Brython exposes browser.timer's API on window too (verify_link_handler).
        return BROWSER.timer.set_timeout(callback, ms)

    def close(self):
        self.closes += 1

    @staticmethod
    def encodeURIComponent(value):
        from urllib.parse import quote

        return quote(str(value), safe="")


class FakeBrowser:
    """Builds the singletons and registers them as the ``browser`` package.

    Import this module (via ``frontend_tests/conftest.py``) BEFORE any
    frontend module so the fake package is in ``sys.modules`` first.
    """

    BASE_URL = "http://api.test"

    def __init__(self):
        self.document = FakeDocument()
        self.ajax = FakeAjax()
        self.timer = FakeTimer()
        self.window = FakeWindow(self.BASE_URL)
        self.storage = FakeStorage()

    def install(self):
        browser_module = types.ModuleType("browser")
        browser_module.ajax = self.ajax
        browser_module.document = self.document
        browser_module.timer = self.timer
        browser_module.window = self.window
        browser_module.html = FakeHtml
        local_storage = types.ModuleType("browser.local_storage")
        local_storage.storage = self.storage
        browser_module.local_storage = local_storage
        sys.modules["browser"] = browser_module
        sys.modules["browser.local_storage"] = local_storage
        return self

    def reset(self, page_html=""):
        """In-place reset of every singleton (object identity is fixed by import time)."""
        self.document.set_html(page_html)
        self.ajax.reset()
        self.timer.reset()
        self.window.reset()
        self.storage.clear()


BROWSER = FakeBrowser().install()
