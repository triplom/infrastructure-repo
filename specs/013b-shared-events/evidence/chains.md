| Scenario | Chain, in order (an event marked optional may be absent; every other one is required by `validate --complete`) |
|---|---|
| `incremental-change` | `change_pushed`, `build_started`, `image_pushed`, `manifest_committed`, `change_detected`, `apply_started`, `apply_finished`, `ready`, `all_ready` |
| `rollback` | `change_pushed`, `build_started`, `image_pushed`, `manifest_committed`, `change_detected`, `apply_started`, `apply_finished`, `ready`, `all_ready` |
| `first-deploy` | `manual_action`, `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected`, `apply_started`, `apply_finished`, `ready`, `all_ready` |
| `drift-scale` | `drift_injected`, `drift_detected` (optional), `manual_action` (optional), `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected` (optional), `apply_started` (optional), `apply_finished` (optional), `drift_corrected` |
| `drift-edit` | `drift_injected`, `drift_detected` (optional), `manual_action` (optional), `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected` (optional), `apply_started` (optional), `apply_finished` (optional), `drift_corrected` |
| `drift-delete` | `drift_injected`, `drift_detected` (optional), `manual_action` (optional), `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected` (optional), `apply_started` (optional), `apply_finished` (optional), `drift_corrected` |
