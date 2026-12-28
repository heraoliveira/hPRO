"""O hPRO pelo celular: painéis, ordens e conversa no Telegram dela (RN-158, RN-159).

`link` escuta e entrega; `words` entende o que ela escreveu; `pages` monta os painéis; `orders` faz o que ela mandou;
`chat` conversa com a IA do PC."""
from .link import Remote

__all__ = ["Remote"]
