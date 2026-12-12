"""Allow-list cleaning of HTML mail before it is shown (inside a script-less sandboxed frame)."""
import base64
import re
from html import escape
from html.parser import HTMLParser

TAGS = set("a abbr acronym address article aside b bdi bdo big blockquote br caption center cite code col colgroup dd del "
           "details dfn div dl dt em fieldset figcaption figure font footer h1 h2 h3 h4 h5 h6 header hr i img ins kbd label "
           "legend li main mark nav ol p pre q s samp section small span strike strong sub summary sup table tbody td tfoot "
           "th thead time tr tt u ul var wbr".split())
VOID = {"br", "col", "hr", "img", "wbr"}
DROP = {"script", "iframe", "object", "embed", "applet", "template", "svg", "math", "noscript", "title", "textarea", "select"}
ATTRS = set("align alt bgcolor border cellpadding cellspacing class color cols colspan dir face height id lang rows rowspan "
            "size span start style summary title type valign width".split())


# the only style properties a signature may carry: nothing that can cover the application
SAFE_PROPERTIES = re.compile(r"\s*(color|background-color|font(-[a-z]+)?|text-[a-z-]+|line-height|margin(-[a-z]+)?|padding(-[a-z]+)?|"
                             r"border(-[a-z-]+)?|list-style(-[a-z]+)?|width|height|max-width|vertical-align|white-space)\s*:", re.I)


def _uncomment(css):
    """Removes CSS comments in one pass (a regular expression needs minutes on crafted input)."""
    out, pos = [], 0
    while True:
        start = css.find("/*", pos)
        if start < 0:
            out.append(css[pos:])
            break
        out.append(css[pos:start])
        end = css.find("*/", start + 2)
        if end < 0:
            break  # an unclosed comment runs to the end
        pos = end + 2
    return "".join(out)


def _css(value):
    value = _uncomment(value)
    if "\\" in value:
        return ""
    value = re.sub(r"@import[^;]*;?", "", value, flags=re.I)
    value = re.sub(r"(url|expression|image-set)\s*\(", "blocked(", value, flags=re.I)
    return value.replace("<", "")


class _Cleaner(HTMLParser):
    def __init__(self, cids, images, strict):
        super().__init__(convert_charrefs=True)
        self.cids, self.images, self.strict = cids, images, strict
        self.out, self.skip, self.style, self.blocked = [], [], False, 0

    def handle_starttag(self, tag, attrs):
        if tag == "embed":
            return  # has no end tag: skipping "until it closes" would hide the rest of the message
        if tag in DROP or (self.strict and tag == "style"):
            self.skip.append(tag)
        if self.skip:
            return
        if tag == "style":
            self.style = True
            self.out.append("<style>")
            return
        if tag not in TAGS:
            return
        clean = []
        for name, value in attrs:
            value = value or ""
            if name == "href" and tag == "a":
                if re.match(r"\s*(https?:|mailto:)", value, re.I):
                    clean.append(("href", value.strip()))
            elif name in ("src", "background") and tag == "img" and name == "src":
                low = value.strip().lower()
                if low.startswith("cid:"):
                    found = self.cids.get(value.strip()[4:])
                    if found:
                        clean.append(("src", f"data:{found[0]};base64,{base64.b64encode(found[1]).decode()}"))
                elif low.startswith("data:image/"):
                    clean.append(("src", value.strip()))
                elif low.startswith(("http://", "https://")):
                    if self.images:
                        clean.append(("src", value.strip()))
                    else:
                        self.blocked += 1
            elif name == "style":
                css = _css(value)
                if self.strict:
                    css = ";".join(d for d in css.split(";") if SAFE_PROPERTIES.match(d))
                clean.append(("style", css))
            elif name in ATTRS and not (self.strict and name in ("id", "class")):
                clean.append((name, value))
        attr = "".join(f' {n}="{escape(v)}"' for n, v in clean)
        self.out.append(f"<{tag}{attr}>")

    def handle_startendtag(self, tag, attrs):
        if tag not in DROP:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
        elif tag == "style" and self.style:
            self.style = False
            self.out.append("</style>")
        elif tag in TAGS and tag not in VOID:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(_css(data) if self.style else escape(data, quote=False))


def clean_html(html, cids=None, images=False, strict=False):
    """Returns (safe html, number of blocked remote images).

    strict is for HTML that is placed into the application's own page (signatures)."""
    parser = _Cleaner(cids or {}, images, strict)
    parser.feed(html)
    parser.close()
    if parser.style:
        parser.out.append("</style>")
    return "".join(parser.out), parser.blocked


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "title"):
            self.skip += 1
        elif tag in ("br", "p", "div", "li", "tr", "h1", "h2", "h3"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "title"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("p", "div", "li", "tr", "blockquote"):
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def to_text(html):
    parser = _Text()
    parser.feed(html)
    parser.close()
    return re.sub(r"\n{3,}", "\n\n", "".join(parser.out)).strip()
