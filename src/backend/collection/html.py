"""Cây HTML nhỏ cho các trang công bố có cấu trúc; không chạy script trong tài liệu."""
from dataclasses import dataclass, field
from html.parser import HTMLParser


@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)

    def all(self, tag=None, cls=None, identifier=None):
        found = []
        if ((tag is None or self.tag == tag) and (cls is None or cls in self.attrs.get('class', '').split())
                and (identifier is None or self.attrs.get('id') == identifier)):
            found.append(self)
        for child in self.children:
            if isinstance(child, Node):
                found.extend(child.all(tag, cls, identifier))
        return found

    def text(self):
        if self.tag in {'script', 'style'}:
            return ''
        body = ''.join(child.text() if isinstance(child, Node) else child for child in self.children)
        return body + ('\n' if self.tag in {'div', 'p', 'br', 'tr', 'li', 'h3', 'h2', 'td'} else '')


class Document(HTMLParser):
    def __init__(self, raw):
        super().__init__(convert_charrefs=True)
        self.root = Node('root')
        self.stack = [self.root]
        self.feed(raw.decode('utf-8-sig') if isinstance(raw, bytes) else raw)

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs))
        self.stack[-1].children.append(node)
        if tag not in {'br', 'img', 'input', 'meta', 'link', 'hr', 'source', 'wbr', 'area', 'base', 'embed'}:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for index in range(len(self.stack)-1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def lines(node):
    return [' '.join(line.split()) for line in node.text().splitlines() if line.strip()]
