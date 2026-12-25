"""Le base64 d'un résultat d'outil ne part jamais au fournisseur."""

import base64
import json

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
PNG_URL = "data:image/png;base64," + base64.b64encode(PNG).decode()


def test_provider_messages_never_contain_data_url() -> None:
    from uh.providers import request_messages

    messages = [
        {"role": "user", "content": "trace"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "execute_code", "arguments": "{}"},
                }
            ],
        },
        {
            "role": "tool",
            "name": "execute_code",
            "tool_call_id": "c1",
            "content": json.dumps(
                {
                    "ok": True,
                    "exit_code": 0,
                    "images": [
                        {
                            "mime": "image/png",
                            "bytes": len(PNG),
                            "data_url": PNG_URL,
                            "url": "/runs/run-x/artifacts/chart.png",
                        }
                    ],
                }
            ),
        },
    ]
    for wire in ("openai", "ollama", "anthropic", "gemini", "wire-inconnu"):
        cleaned = request_messages(messages, wire=wire, tools=None)
        tool = next(message for message in cleaned if message.get("role") == "tool")
        content = tool.get("content")
        text = content if isinstance(content, str) else json.dumps(content)
        assert "data:image/png;base64," not in text, wire
        assert "/runs/run-x/artifacts/chart.png" in text, "l'url et la note restent visibles"
