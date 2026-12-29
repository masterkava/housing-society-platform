# audit

Keeps who did what, to which object, when and why, for one society, one user
account, or the platform.

- **Public**: `record_audit`, `record_account_audit`, `record_platform_audit`,
  `Change`.
- **Permissions**: `audit.record.read`.
- **Events**: none.
- **Invariants**: a record commits together with the change it describes. The run-time role can
  insert and read records, never change or delete them. Values marked sensitive are stored masked.
  `digest` covers every other column, so a record can be compared with its write-once copy.

Each of the three has its own table, because each table has exactly one data class.
