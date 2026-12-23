// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.repository.managed.managed_repository_change_set.ManagedRepositoryChangeSet

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { ManagedRepositoryCommitData, ManagedRepositoryCommitStore } from "./ManagedRepositoryCommit.generated";
import { RepositoryChangeData, RepositoryChangeStore } from "./RepositoryChange.generated";
import { ReturnedChangeData, ReturnedChangeStore } from "./ReturnedChange.generated";
import { ReviewDecisionData, ReviewDecisionStore } from "./ReviewDecision.generated";
import { ResetApprovalData, ResetApprovalStore } from "./ResetApproval.generated";

export interface ManagedRepositoryChangeSetData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "ManagedRepositoryChangeSet";
    session_id: string;
    delivered: boolean;
    handed_in_at: number;
    count: number;
    title: string;
    loaded: boolean;
    commits: Record<string, ManagedRepositoryCommitData>;
    files: RepositoryChangeData[];
    tip: string;
    returned: ReturnedChangeData[];
    combined_review: ReviewDecisionData[];
    reset_approvals: ResetApprovalData[];
    squash_description: string;
    paths: string[];
}

export class ManagedRepositoryChangeSetStore {
    readonly _entity_class_name = "ManagedRepositoryChangeSet" as const;
    session_id: string;
    delivered: boolean;
    handed_in_at: number;
    count: number;
    title: string;
    loaded: boolean;
    commits: Record<string, ManagedRepositoryCommitStore>;
    files: RepositoryChangeStore[];
    tip: string;
    returned: ReturnedChangeStore[];
    combined_review: ReviewDecisionStore[];
    reset_approvals: ResetApprovalStore[];
    squash_description: string;
    paths: string[];
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: ManagedRepositoryChangeSetData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.session_id = wrapEntity(data.session_id, transport, [...chainPath, "session_id"]);
        this.delivered = wrapEntity(data.delivered, transport, [...chainPath, "delivered"]);
        this.handed_in_at = wrapEntity(data.handed_in_at, transport, [...chainPath, "handed_in_at"]);
        this.count = wrapEntity(data.count, transport, [...chainPath, "count"]);
        this.title = wrapEntity(data.title, transport, [...chainPath, "title"]);
        this.loaded = wrapEntity(data.loaded, transport, [...chainPath, "loaded"]);
        this.commits = Object.fromEntries(
            Object.entries(data.commits ?? {}).map(([key, val]) => [
                key, wrapEntity(val, transport, [...chainPath, "commits", key]),
            ])
        ) as Record<string, ManagedRepositoryCommitStore>;
        this.files = wrapEntity(data.files, transport, [...chainPath, "files"]);
        this.tip = wrapEntity(data.tip, transport, [...chainPath, "tip"]);
        this.returned = wrapEntity(data.returned, transport, [...chainPath, "returned"]);
        this.combined_review = wrapEntity(data.combined_review, transport, [...chainPath, "combined_review"]);
        this.reset_approvals = wrapEntity(data.reset_approvals, transport, [...chainPath, "reset_approvals"]);
        this.squash_description = wrapEntity(data.squash_description, transport, [...chainPath, "squash_description"]);
        this.paths = wrapEntity(data.paths, transport, [...chainPath, "paths"]);
        makeObservable(this, {
            session_id: observable,
            delivered: observable,
            handed_in_at: observable,
            count: observable,
            title: observable,
            loaded: observable,
            commits: observable,
            files: observable,
            tip: observable,
            returned: observable,
            combined_review: observable,
            reset_approvals: observable,
            squash_description: observable,
            paths: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async load(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "load", [], {});
    }

    async unload(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "unload", [], {});
    }

    async set_combined_decision(path: any, decision: any, reason?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_combined_decision", [path, decision, reason], {});
    }

    async clear_combined_decision(path?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "clear_combined_decision", [path], {});
    }

    async forget_review(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "forget_review", [], {});
    }

    async stop_waiting(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "stop_waiting", [], {});
    }

    async rejected(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "rejected", [], {});
    }

    async land(mode?: any, squash?: any, description?: any, message?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "land", [mode, squash, description, message], {});
    }

    async return_(backend?: any, comment?: any, session?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "return_", [backend, comment, session], {});
    }

    async drop(change_ids: any, reason?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "drop", [change_ids, reason], {});
    }

    async move(change_ids: any, into: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "move", [change_ids, into], {});
    }
}

registerEntity("ManagedRepositoryChangeSet", ManagedRepositoryChangeSetStore, "session_id");
