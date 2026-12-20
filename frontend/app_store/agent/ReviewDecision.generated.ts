// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.shared.types.repository.ReviewDecision

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { Decision } from "./Decision.generated";

export interface ReviewDecisionData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "ReviewDecision";
    path: string;
    decision: Decision;
    reason: string;
    hunk: Record<string, unknown> | null;
    fingerprint: string;
}

export class ReviewDecisionStore {
    readonly _entity_class_name = "ReviewDecision" as const;
    path: string;
    decision: Decision;
    reason: string;
    hunk: Record<string, unknown> | null;
    fingerprint: string;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: ReviewDecisionData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.path = wrapEntity(data.path, transport, [...chainPath, "path"]);
        this.decision = wrapEntity(data.decision, transport, [...chainPath, "decision"]);
        this.reason = wrapEntity(data.reason, transport, [...chainPath, "reason"]);
        this.hunk = wrapEntity(data.hunk, transport, [...chainPath, "hunk"]) ?? null;
        this.fingerprint = wrapEntity(data.fingerprint, transport, [...chainPath, "fingerprint"]);
        makeObservable(this, {
            path: observable,
            decision: observable,
            reason: observable,
            hunk: observable,
            fingerprint: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("ReviewDecision", ReviewDecisionStore);
