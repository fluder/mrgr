// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.shared.types.repository.ResetApproval

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface ResetApprovalData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "ResetApproval";
    change_id: string;
    title: string;
}

export class ResetApprovalStore {
    readonly _entity_class_name = "ResetApproval" as const;
    change_id: string;
    title: string;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: ResetApprovalData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.change_id = wrapEntity(data.change_id, transport, [...chainPath, "change_id"]);
        this.title = wrapEntity(data.title, transport, [...chainPath, "title"]);
        makeObservable(this, {
            change_id: observable,
            title: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("ResetApproval", ResetApprovalStore);
