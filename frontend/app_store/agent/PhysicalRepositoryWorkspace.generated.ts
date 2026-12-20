// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.repository.physical.physical_repository_workspace.PhysicalRepositoryWorkspace

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { RepositoryChangeData, RepositoryChangeStore } from "./RepositoryChange.generated";
import { FileConflictsData, FileConflictsStore } from "./FileConflicts.generated";
import { TechDebtContextData, TechDebtContextStore } from "./TechDebtContext.generated";
import { CodeSearchContextData, CodeSearchContextStore } from "./CodeSearchContext.generated";

export interface PhysicalRepositoryWorkspaceData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "PhysicalRepositoryWorkspace";
    name: string;
    changes: RepositoryChangeData[];
    conflicts: FileConflictsData[];
    ahead: number;
    behind: number;
    pending_merge: boolean;
    pending_stash_merge: boolean;
    stash_conflict: boolean;
    can_commit: boolean;
    tech_debt: TechDebtContextData;
    code_search: CodeSearchContextData;
}

export class PhysicalRepositoryWorkspaceStore {
    readonly _entity_class_name = "PhysicalRepositoryWorkspace" as const;
    name: string;
    changes: RepositoryChangeStore[];
    conflicts: FileConflictsStore[];
    ahead: number;
    behind: number;
    pending_merge: boolean;
    pending_stash_merge: boolean;
    stash_conflict: boolean;
    can_commit: boolean;
    tech_debt: TechDebtContextStore;
    code_search: CodeSearchContextStore;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: PhysicalRepositoryWorkspaceData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]);
        this.changes = wrapEntity(data.changes, transport, [...chainPath, "changes"]);
        this.conflicts = wrapEntity(data.conflicts, transport, [...chainPath, "conflicts"]);
        this.ahead = wrapEntity(data.ahead, transport, [...chainPath, "ahead"]);
        this.behind = wrapEntity(data.behind, transport, [...chainPath, "behind"]);
        this.pending_merge = wrapEntity(data.pending_merge, transport, [...chainPath, "pending_merge"]);
        this.pending_stash_merge = wrapEntity(data.pending_stash_merge, transport, [...chainPath, "pending_stash_merge"]);
        this.stash_conflict = wrapEntity(data.stash_conflict, transport, [...chainPath, "stash_conflict"]);
        this.can_commit = wrapEntity(data.can_commit, transport, [...chainPath, "can_commit"]);
        this.tech_debt = wrapEntity(data.tech_debt, transport, [...chainPath, "tech_debt"]);
        this.code_search = wrapEntity(data.code_search, transport, [...chainPath, "code_search"]);
        makeObservable(this, {
            name: observable,
            changes: observable,
            conflicts: observable,
            ahead: observable,
            behind: observable,
            pending_merge: observable,
            pending_stash_merge: observable,
            stash_conflict: observable,
            can_commit: observable,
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

    async abort_merge(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "abort_merge", [], {});
    }

    async refresh(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "refresh", [], {});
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

    async diff(path: any, a?: any, staged?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "diff", [path, a, staged], {});
    }

    async push(remote?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "push", [remote], {});
    }

    async pull(remote?: any, allow_merge?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "pull", [remote, allow_merge], {});
    }
}

registerEntity("PhysicalRepositoryWorkspace", PhysicalRepositoryWorkspaceStore);
