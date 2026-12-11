# Roster management

Choose an event and open **Roster** to use IRM 2.0. All six workflows run offline. Review also offers individual certificate and email editing and optional single-note Qwen correction. [Local Qwen setup](installation.md#optional-local-qwen)

| Workflow | Available actions |
| --- | --- |
| Correct data | Replace a name or explicit email for one selected person, or set a program for multiple selected participants. Student ID and selected-address edits are available in Review. |
| Add participants | Enter rows individually or paste tab-separated spreadsheet rows. IDs stay strings, including leading zeros. |
| Find duplicates | Inspect shared student IDs or email addresses across the active roster. |
| Filter and sort | Change the browser view by search, program, status, or sort order. Saved order and delivery state stay intact. |
| Normalize data | Standardize name capitalization or trim outer email whitespace for explicitly selected rows. |
| Archive participants | Choose rows and confirm archive intent before creating a preview. Delivery records and reserved identities stay intact. |

Changes show before-and-after values, counts, and review flags. Applying requires approval of the versioned preview. Reload the roster if another edit makes a preview stale. Undo is available for the latest eligible revision, including after reopening the app. Later roster changes or live delivery can make a revision ineligible. Each batch supports up to 500 selected or newly added participants.

In Review, Qwen can propose an individual correction from pasted text. A conflict between a name and a student ID requires clarification. A proposal can fill only the matching selected participant's form. Switching participants or editing the note invalidates previous proposals and pending responses. Click **Save and regenerate** when the form is correct.

## Local API and operation behavior

The Roster tab reads `/api/events/{event_id}/roster/state` for rows, conflicts, and the current version. Its structured mutation preview endpoint is `/api/events/{event_id}/roster/controls/preview`. It accepts explicit database row identities, preventing a duplicate student ID from silently selecting multiple participants. The existing typed plan endpoint continues to support advanced explicit plans.

1. Post a typed plan to `/api/events/{event_id}/roster/preview`. The result has complete before-and-after rosters, counts, an optional filtered view, validation warnings, and a preview ID and version. A conflict check also groups colliding student IDs and addresses for manual review.
2. Review the result and post `{"approved":true,"version":"<preview version>"}` to `/api/events/{event_id}/roster/previews/{preview_id}/apply`. The service applies only that stored preview, with a fresh snapshot and delivery check inside the SQLite write transaction. The response includes the applied revision ID and version.
3. To undo an applied revision, post the same explicit approval shape with the applied version to `/api/events/{event_id}/roster/revisions/{revision_id}/undo`. Undo requires the exact post-apply roster state. It restores the previous artifact revision and clears affected unsent approvals. Live delivery history stays intact.

The supported actions are `set`, `normalize`, `add`, `remove`, `filter`, `sort`, and `check_conflicts`. Selectors combine field conditions with AND. Each condition can list alternatives. Use `scope: "one"` for an exact individual match and `scope: "many"` for explicit bulk operations. IDs match as strings. Mutation selectors are evaluated against the original roster. Conflicting assignments to one field and an edit and removal of the same row are rejected. A filter returns a view and does not change the delivery roster. A sort saves display order. New participants need a supplied name and ID. Missing program or email values stay blank, with any derived address shown through the existing address rules.

Example plan for a fictional event:

```json
{
  "operations": [
    {
      "action": "set",
      "select": {"scope": "many", "conditions": [{"field": "program", "values": ["BSSE", "Software Engineering"]}]},
      "program": "BS Software Engineering"
    },
    {"action": "sort", "field": "name"}
  ]
}
```

## Delivery and files

Delivery-protected participants are marked in Review and Roster. Edits, archive, undo, and event deletion respect the same protection for live sends, uncertain live delivery, and in-flight attempts in either mode. Regenerate batch applies placement to eligible participants and carries protected PDFs and email previews forward byte for byte. Missing protected artifacts must be restored from an original copy.

Removed participants are archived under their original database identities, and their IDs remain reserved. The engine rejects modifying or removing a participant with an in-flight attempt, a live send, or live delivery uncertainty. Adding a participant creates fresh pending delivery rows. Approval hashes for untouched recipients survive because their email files are copied byte for byte. The normal Gmail account verification, approval checks and atomic send claim still govern dispatch.

Changes build a separate artifact directory and switch the event's active directory in the database transaction. A render or copy failure rolls back the database state and removes the failed revision when the filesystem permits. A process interruption before commit can leave an unreferenced directory. Earlier committed artifacts are retained for undo, so repeated roster changes use additional disk space. Keep the database and the entire event output directory together when moving a workspace.
