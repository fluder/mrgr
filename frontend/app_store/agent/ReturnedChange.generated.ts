// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.shared.types.repository.ReturnedChange

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface ReturnedChangeData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "ReturnedChange";
    session_id: string;
    change_id: string;
    title: string;
    reason: string;
    files: string[];
    verdict: string;
    approved_fingerprint: string;
}

export class ReturnedChangeStore {
    readonly _entity_class_name = "ReturnedChange" as const;
    session_id: string;
    change_id: string;
    title: string;
    reason: string;
    files: string[];
    verdict: string;
    approved_fingerprint: string;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: ReturnedChangeData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.session_id = wrapEntity(data.session_id, transport, [...chainPath, "session_id"]);
        this.change_id = wrapEntity(data.change_id, transport, [...chainPath, "change_id"]);
        this.title = wrapEntity(data.title, transport, [...chainPath, "title"]);
        this.reason = wrapEntity(data.reason, transport, [...chainPath, "reason"]);
        this.files = wrapEntity(data.files, transport, [...chainPath, "files"]);
        this.verdict = wrapEntity(data.verdict, transport, [...chainPath, "verdict"]);
        this.approved_fingerprint = wrapEntity(data.approved_fingerprint, transport, [...chainPath, "approved_fingerprint"]);
        makeObservable(this, {
            session_id: observable,
            change_id: observable,
            title: observable,
            reason: observable,
            files: observable,
            verdict: observable,
            approved_fingerprint: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("ReturnedChange", ReturnedChangeStore);
