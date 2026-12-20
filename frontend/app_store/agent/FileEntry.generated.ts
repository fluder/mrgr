// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.file_entry.FileEntry

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface FileEntryData {
    path: string;
    name: string;
    sys_path: string;
    is_dir: boolean;
    is_empty: boolean;
    modified_at: number;
}
