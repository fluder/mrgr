// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.repository.managed.managed_repository_worktree.ManagedRepositoryWorktree

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { RepositoryChangeData, RepositoryChangeStore } from "./RepositoryChange.generated";
import { ManagedRepositoryCommitData, ManagedRepositoryCommitStore } from "./ManagedRepositoryCommit.generated";
import { SandboxData, SandboxStore } from "./Sandbox.generated";
import { TechDebtContextData, TechDebtContextStore } from "./TechDebtContext.generated";
import { CodeSearchContextData, CodeSearchContextStore } from "./CodeSearchContext.generated";

export interface ManagedRepositoryWorktreeData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "ManagedRepositoryWorktree";
    branch: string;
    name: string;
    path: string;
    changes: RepositoryChangeData[];
    behind: number;
    conflicts: string[];
    commits: Record<string, ManagedRepositoryCommitData>;
    sandbox: SandboxData;
    tech_debt: TechDebtContextData;
    code_search: CodeSearchContextData;
}

export class ManagedRepositoryWorktreeStore {
    readonly _entity_class_name = "ManagedRepositoryWorktree" as const;
    branch: string;
    name: string;
    path: string;
    changes: RepositoryChangeStore[];
    behind: number;
    conflicts: string[];
    commits: Record<string, ManagedRepositoryCommitStore>;
    sandbox: SandboxStore;
    tech_debt: TechDebtContextStore;
    code_search: CodeSearchContextStore;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: ManagedRepositoryWorktreeData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.branch = wrapEntity(data.branch, transport, [...chainPath, "branch"]);
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]);
        this.path = wrapEntity(data.path, transport, [...chainPath, "path"]);
        this.changes = wrapEntity(data.changes, transport, [...chainPath, "changes"]);
        this.behind = wrapEntity(data.behind, transport, [...chainPath, "behind"]);
        this.conflicts = wrapEntity(data.conflicts, transport, [...chainPath, "conflicts"]);
        this.commits = Object.fromEntries(
            Object.entries(data.commits ?? {}).map(([key, val]) => [
                key, wrapEntity(val, transport, [...chainPath, "commits", key]),
            ])
        ) as Record<string, ManagedRepositoryCommitStore>;
        this.sandbox = wrapEntity(data.sandbox, transport, [...chainPath, "sandbox"]);
        this.tech_debt = wrapEntity(data.tech_debt, transport, [...chainPath, "tech_debt"]);
        this.code_search = wrapEntity(data.code_search, transport, [...chainPath, "code_search"]);
        makeObservable(this, {
            branch: observable,
            name: observable,
            path: observable,
            changes: observable,
            behind: observable,
            conflicts: observable,
            commits: observable,
            sandbox: observable,
            tech_debt: observable,
            code_search: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("ManagedRepositoryWorktree", ManagedRepositoryWorktreeStore);
