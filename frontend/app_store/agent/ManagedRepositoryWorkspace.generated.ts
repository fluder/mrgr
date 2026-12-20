// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.repository.managed.managed_repository_workspace.ManagedRepositoryWorkspace

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { RepositoryChangeData, RepositoryChangeStore } from "./RepositoryChange.generated";
import { FileConflictsData, FileConflictsStore } from "./FileConflicts.generated";
import { ManagedRepositoryWorktreeData, ManagedRepositoryWorktreeStore } from "./ManagedRepositoryWorktree.generated";
import { ManagedRepositoryChangeSetData, ManagedRepositoryChangeSetStore } from "./ManagedRepositoryChangeSet.generated";
import { TechDebtContextData, TechDebtContextStore } from "./TechDebtContext.generated";
import { CodeSearchContextData, CodeSearchContextStore } from "./CodeSearchContext.generated";

export interface ManagedRepositoryWorkspaceData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "ManagedRepositoryWorkspace";
    name: string;
    changes: RepositoryChangeData[];
    conflicts: FileConflictsData[];
    ahead: number;
    behind: number;
    worktrees: Record<string, ManagedRepositoryWorktreeData>;
    change_sets: Record<string, ManagedRepositoryChangeSetData>;
    pending_merge: boolean;
    can_commit: boolean;
    changes_known: boolean;
    engine: string;
    tech_debt: TechDebtContextData;
    code_search: CodeSearchContextData;
}

export class ManagedRepositoryWorkspaceStore {
    readonly _entity_class_name = "ManagedRepositoryWorkspace" as const;
    name: string;
    changes: RepositoryChangeStore[];
    conflicts: FileConflictsStore[];
    ahead: number;
    behind: number;
    worktrees: Record<string, ManagedRepositoryWorktreeStore>;
    change_sets: Record<string, ManagedRepositoryChangeSetStore>;
    pending_merge: boolean;
    can_commit: boolean;
    changes_known: boolean;
    engine: string;
    tech_debt: TechDebtContextStore;
    code_search: CodeSearchContextStore;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: ManagedRepositoryWorkspaceData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]);
        this.changes = wrapEntity(data.changes, transport, [...chainPath, "changes"]);
        this.conflicts = wrapEntity(data.conflicts, transport, [...chainPath, "conflicts"]);
        this.ahead = wrapEntity(data.ahead, transport, [...chainPath, "ahead"]);
        this.behind = wrapEntity(data.behind, transport, [...chainPath, "behind"]);
        this.worktrees = Object.fromEntries(
            Object.entries(data.worktrees ?? {}).map(([key, val]) => [
                key, wrapEntity(val, transport, [...chainPath, "worktrees", key]),
            ])
        ) as Record<string, ManagedRepositoryWorktreeStore>;
        this.change_sets = Object.fromEntries(
            Object.entries(data.change_sets ?? {}).map(([key, val]) => [
                key, wrapEntity(val, transport, [...chainPath, "change_sets", key]),
            ])
        ) as Record<string, ManagedRepositoryChangeSetStore>;
        this.pending_merge = wrapEntity(data.pending_merge, transport, [...chainPath, "pending_merge"]);
        this.can_commit = wrapEntity(data.can_commit, transport, [...chainPath, "can_commit"]);
        this.changes_known = wrapEntity(data.changes_known, transport, [...chainPath, "changes_known"]);
        this.engine = wrapEntity(data.engine, transport, [...chainPath, "engine"]);
        this.tech_debt = wrapEntity(data.tech_debt, transport, [...chainPath, "tech_debt"]);
        this.code_search = wrapEntity(data.code_search, transport, [...chainPath, "code_search"]);
        makeObservable(this, {
            name: observable,
            changes: observable,
            conflicts: observable,
            ahead: observable,
            behind: observable,
            worktrees: observable,
            change_sets: observable,
            pending_merge: observable,
            can_commit: observable,
            changes_known: observable,
            engine: observable,
            tech_debt: observable,
            code_search: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async get_sandbox(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "get_sandbox", [], {});
    }

    async get_or_create_worktree(session_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "get_or_create_worktree", [session_id], {});
    }

    async stage(paths?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "stage", [paths], {});
    }

    async unstage(paths?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "unstage", [paths], {});
    }

    async revert(paths?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "revert", [paths], {});
    }

    async reset(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "reset", [], {});
    }

    async commit(message: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "commit", [message], {});
    }

    async abort_merge(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "abort_merge", [], {});
    }

    async diff(path: any, a?: any, staged?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "diff", [path, a, staged], {});
    }

    async diff_change(change_id: any, path: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "diff_change", [change_id, path], {});
    }

    async diff_task(session_id: any, path: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "diff_task", [session_id, path], {});
    }

    async overlay_dir(session_id: any, change_id?: any, rel_dir?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "overlay_dir", [session_id, change_id, rel_dir], {});
    }

    async overlay_file(session_id: any, change_id: any, path: any, max_size?: any, bytes?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "overlay_file", [session_id, change_id, path, max_size, bytes], {});
    }

    async push(remote?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "push", [remote], {});
    }

    async pull(remote?: any, allow_merge?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "pull", [remote, allow_merge], {});
    }

    async refresh(fetch?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "refresh", [fetch], {});
    }
}

registerEntity("ManagedRepositoryWorkspace", ManagedRepositoryWorkspaceStore);
