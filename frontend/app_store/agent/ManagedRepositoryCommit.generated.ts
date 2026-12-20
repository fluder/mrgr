// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.repository.managed.managed_repository_commit.ManagedRepositoryCommit

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { RepositoryChangeData, RepositoryChangeStore } from "./RepositoryChange.generated";
import { ReviewDecisionData, ReviewDecisionStore } from "./ReviewDecision.generated";

export interface ManagedRepositoryCommitData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "ManagedRepositoryCommit";
    change_id: string;
    seq_number: number;
    commit_id: string;
    description: string;
    author: string;
    timestamp: number;
    files: RepositoryChangeData[];
    review: ReviewDecisionData[];
    conflict_state: string;
    conflict: boolean;
    conflict_files: string[];
    conflict_reason: string;
    branch_conflicts: string[];
}

export class ManagedRepositoryCommitStore {
    readonly _entity_class_name = "ManagedRepositoryCommit" as const;
    change_id: string;
    seq_number: number;
    commit_id: string;
    description: string;
    author: string;
    timestamp: number;
    files: RepositoryChangeStore[];
    review: ReviewDecisionStore[];
    conflict_state: string;
    conflict: boolean;
    conflict_files: string[];
    conflict_reason: string;
    branch_conflicts: string[];
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: ManagedRepositoryCommitData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.change_id = wrapEntity(data.change_id, transport, [...chainPath, "change_id"]);
        this.seq_number = wrapEntity(data.seq_number, transport, [...chainPath, "seq_number"]);
        this.commit_id = wrapEntity(data.commit_id, transport, [...chainPath, "commit_id"]);
        this.description = wrapEntity(data.description, transport, [...chainPath, "description"]);
        this.author = wrapEntity(data.author, transport, [...chainPath, "author"]);
        this.timestamp = wrapEntity(data.timestamp, transport, [...chainPath, "timestamp"]);
        this.files = wrapEntity(data.files, transport, [...chainPath, "files"]);
        this.review = wrapEntity(data.review, transport, [...chainPath, "review"]);
        this.conflict_state = wrapEntity(data.conflict_state, transport, [...chainPath, "conflict_state"]);
        this.conflict = wrapEntity(data.conflict, transport, [...chainPath, "conflict"]);
        this.conflict_files = wrapEntity(data.conflict_files, transport, [...chainPath, "conflict_files"]);
        this.conflict_reason = wrapEntity(data.conflict_reason, transport, [...chainPath, "conflict_reason"]);
        this.branch_conflicts = wrapEntity(data.branch_conflicts, transport, [...chainPath, "branch_conflicts"]);
        makeObservable(this, {
            change_id: observable,
            seq_number: observable,
            commit_id: observable,
            description: observable,
            author: observable,
            timestamp: observable,
            files: observable,
            review: observable,
            conflict_state: observable,
            conflict: observable,
            conflict_files: observable,
            conflict_reason: observable,
            branch_conflicts: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async set_review_decision(path: any, decision: any, reason?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_review_decision", [path, decision, reason], {});
    }

    async clear_review_decision(path?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "clear_review_decision", [path], {});
    }

    async forget_review(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "forget_review", [], {});
    }
}

registerEntity("ManagedRepositoryCommit", ManagedRepositoryCommitStore);
