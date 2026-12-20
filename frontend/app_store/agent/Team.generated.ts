// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.catalog.Team

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { TeamMemberData, TeamMemberStore } from "./TeamMember.generated";

export interface TeamData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "Team";
    id: string;
    name: string;
    members: TeamMemberData[];
    used_in: string[];
    settings: Record<string, number | string>;
    member_overrides: Record<string, Record<string, number | string>>;
}

export class TeamStore {
    readonly _entity_class_name = "Team" as const;
    id: string;
    name: string;
    members: TeamMemberStore[];
    used_in: string[];
    settings: Record<string, number | string>;
    member_overrides: Record<string, Record<string, number | string>>;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: TeamData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.id = wrapEntity(data.id, transport, [...chainPath, "id"]);
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]);
        this.members = wrapEntity(data.members, transport, [...chainPath, "members"]);
        this.used_in = wrapEntity(data.used_in, transport, [...chainPath, "used_in"]);
        this.settings = wrapEntity(data.settings, transport, [...chainPath, "settings"]);
        this.member_overrides = wrapEntity(data.member_overrides, transport, [...chainPath, "member_overrides"]);
        makeObservable(this, {
            id: observable,
            name: observable,
            members: observable,
            used_in: observable,
            settings: observable,
            member_overrides: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("Team", TeamStore);
