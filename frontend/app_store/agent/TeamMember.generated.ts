// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.catalog.TeamMember

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface TeamMemberData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "TeamMember";
    id: string;
    name: string;
    role: string;
    persona: string;
    backend: string | null;
    model: string | null;
    effort: string | null;
    doer_model: string | null;
    doer_effort: string | null;
}

export class TeamMemberStore {
    readonly _entity_class_name = "TeamMember" as const;
    id: string;
    name: string;
    role: string;
    persona: string;
    backend: string | null;
    model: string | null;
    effort: string | null;
    doer_model: string | null;
    doer_effort: string | null;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: TeamMemberData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.id = wrapEntity(data.id, transport, [...chainPath, "id"]);
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]);
        this.role = wrapEntity(data.role, transport, [...chainPath, "role"]);
        this.persona = wrapEntity(data.persona, transport, [...chainPath, "persona"]);
        this.backend = wrapEntity(data.backend, transport, [...chainPath, "backend"]) ?? null;
        this.model = wrapEntity(data.model, transport, [...chainPath, "model"]) ?? null;
        this.effort = wrapEntity(data.effort, transport, [...chainPath, "effort"]) ?? null;
        this.doer_model = wrapEntity(data.doer_model, transport, [...chainPath, "doer_model"]) ?? null;
        this.doer_effort = wrapEntity(data.doer_effort, transport, [...chainPath, "doer_effort"]) ?? null;
        makeObservable(this, {
            id: observable,
            name: observable,
            role: observable,
            persona: observable,
            backend: observable,
            model: observable,
            effort: observable,
            doer_model: observable,
            doer_effort: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("TeamMember", TeamMemberStore);
