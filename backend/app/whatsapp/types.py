from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass
class ReplyButton:
    id: str
    title: str


@dataclass
class ListRow:
    id: str
    title: str
    description: str = ""


@dataclass
class ListSection:
    title: str
    rows: list[ListRow]


@dataclass
class OutgoingMessage:
    kind: Literal["text", "buttons", "list"]
    body: str
    buttons: list[ReplyButton] = field(default_factory=list)
    list_button: str = "Scegli"
    sections: list[ListSection] = field(default_factory=list)
    header: str = ""
    footer: str = ""

    def to_payload(self) -> dict[str, Any]:
        if self.kind == "text":
            return {"type": "text", "text": {"body": self.body}}
        if self.kind == "buttons":
            interactive: dict[str, Any] = {
                "type": "button",
                "body": {"text": self.body},
                "action": {
                    "buttons": [
                        {"type": "reply", "reply": {"id": button.id, "title": button.title[:20]}}
                        for button in self.buttons[:3]
                    ]
                },
            }
            if self.header:
                interactive["header"] = {"type": "text", "text": self.header[:60]}
            if self.footer:
                interactive["footer"] = {"text": self.footer[:60]}
            return {"type": "interactive", "interactive": interactive}

        interactive = {
            "type": "list",
            "body": {"text": self.body},
            "action": {
                "button": self.list_button[:20],
                "sections": [
                    {
                        "title": section.title[:24],
                        "rows": [
                            {
                                "id": row.id[:200],
                                "title": row.title[:24],
                                **({"description": row.description[:72]} if row.description else {}),
                            }
                            for row in section.rows
                        ],
                    }
                    for section in self.sections
                ],
            },
        }
        if self.header:
            interactive["header"] = {"type": "text", "text": self.header[:60]}
        if self.footer:
            interactive["footer"] = {"text": self.footer[:60]}
        return {"type": "interactive", "interactive": interactive}

    def as_demo_dict(self) -> dict[str, Any]:
        payload = self.to_payload()
        demo: dict[str, Any] = {
            "kind": self.kind,
            "body": self.body,
            "header": self.header,
            "footer": self.footer,
        }
        if self.kind == "buttons":
            demo["buttons"] = [{"id": b.id, "title": b.title[:20]} for b in self.buttons[:3]]
        if self.kind == "list":
            demo["list_button"] = self.list_button[:20]
            demo["sections"] = [
                {
                    "title": section.title[:24],
                    "rows": [
                        {"id": row.id, "title": row.title[:24], "description": row.description[:72]}
                        for row in section.rows
                    ],
                }
                for section in self.sections
            ]
        demo["whatsapp"] = payload
        demo["plain_text"] = self.as_plain_text()
        demo["choices"] = self.choice_map()
        return demo

    def choice_items(self) -> list[tuple[str, str, str]]:
        if self.kind == "buttons":
            return [(button.id, button.title, "") for button in self.buttons[:3]]
        if self.kind == "list":
            items: list[tuple[str, str, str]] = []
            for section in self.sections:
                for row in section.rows:
                    items.append((row.id, row.title, row.description))
            return items
        return []

    def choice_map(self) -> dict[str, str]:
        return {str(index): item[0] for index, item in enumerate(self.choice_items(), start=1)}

    def as_plain_text(self) -> str:
        lines = [self.body.strip()]
        items = self.choice_items()
        if items:
            lines.append("")
            for index, (_choice_id, title, description) in enumerate(items, start=1):
                extra = f" — {description}" if description else ""
                lines.append(f"{index}. {title}{extra}")
            lines.append("")
            lines.append("Rispondi con il numero dell'opzione.")
        if self.footer:
            lines.append(self.footer)
        return "\n".join(line for line in lines if line is not None).strip()


def text_message(body: str) -> OutgoingMessage:
    return OutgoingMessage(kind="text", body=body)


def buttons_message(body: str, buttons: list[tuple[str, str]], footer: str = "") -> OutgoingMessage:
    return OutgoingMessage(
        kind="buttons",
        body=body,
        buttons=[ReplyButton(id=item[0], title=item[1]) for item in buttons],
        footer=footer,
    )


def list_message(
    body: str,
    rows: list[tuple[str, str, str]],
    *,
    button: str = "Scegli",
    section_title: str = "Opzioni",
    header: str = "",
    footer: str = "",
) -> OutgoingMessage:
    return OutgoingMessage(
        kind="list",
        body=body,
        list_button=button,
        header=header,
        footer=footer,
        sections=[
            ListSection(
                title=section_title,
                rows=[ListRow(id=row[0], title=row[1], description=row[2]) for row in rows[:10]],
            )
        ],
    )
