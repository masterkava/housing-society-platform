# notifications

Delivers messages. For now only security messages to one person: codes and alerts.

- **Public**: `AccountMessenger`, `AccountMessage`, `Channel`, `MessageProvider`, `SendFailed`.
- **Events**: none.
- **Invariants**: a code or a phone number is never stored or logged here, only the fact of a
  delivery. Providers are tried in order, each at most twice. With no provider, sending fails.

No real SMS or email provider is connected yet. An SMS adapter needs the DLT registration of the
sender and of each text in `domain/messages.py`. Messages of societies, push and preferences come
with the first feature that needs them.
