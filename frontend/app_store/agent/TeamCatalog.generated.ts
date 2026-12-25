// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.catalog.TeamCatalog

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { TeamData, TeamStore } from "./Team.generated";

export interface TeamCatalogData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "TeamCatalog";
    teams: TeamData[];
}

export class TeamCatalogStore {
    readonly _entity_class_name = "TeamCatalog" as const;
    teams: TeamStore[];
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: TeamCatalogData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.teams = wrapEntity(data.teams, transport, [...chainPath, "teams"]);
        makeObservable(this, {
            teams: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async settings_declaration(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "settings_declaration", [], {});
    }

    async set_setting(team_id: any, key: any, value?: any, member_id?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_setting", [team_id, key, value, member_id], {});
    }

    async running_sessions(team_id: any, keys?: any, models?: any, member_ids?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "running_sessions", [team_id, keys, models, member_ids], {});
    }

    async apply_changes(team_id: any, mode?: any, keys?: any, models?: any, member_ids?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "apply_changes", [team_id, mode, keys, models, member_ids], {});
    }

    async setting_value(team_id: any, key: any, member_id?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "setting_value", [team_id, key, member_id], {});
    }

    async kb_files(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "kb_files", [], {});
    }

    async kb_file(file_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "kb_file", [file_id], {});
    }

    async team(team_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "team", [team_id], {});
    }

    async member(team_id: any, member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "member", [team_id, member_id], {});
    }

    async create_team(name: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "create_team", [name], {});
    }

    async update_team(team_id: any, name: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "update_team", [team_id, name], {});
    }

    async update_member(team_id: any, member_id: any, name: any, role?: any, persona?: any, backend?: any, model?: any, effort?: any, doer_model?: any, doer_effort?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "update_member", [team_id, member_id, name, role, persona, backend, model, effort, doer_model, doer_effort], {});
    }

    async copy_team(team_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "copy_team", [team_id], {});
    }

    async copy_member(team_id: any, member_id: any, target_team_id?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "copy_member", [team_id, member_id, target_team_id], {});
    }

    async remove_team(team_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "remove_team", [team_id], {});
    }

    async remove_member(team_id: any, member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "remove_member", [team_id, member_id], {});
    }

    async add_member(team_id: any, name: any, role?: any, kb?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "add_member", [team_id, name, role, kb], {});
    }

    async move_member(team_id: any, member_id: any, delta: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "move_member", [team_id, member_id, delta], {});
    }

    async template_dirs(team_id: any, member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "template_dirs", [team_id, member_id], {});
    }

    async list_templates(level: any, team_id?: any, member_id?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "list_templates", [level, team_id, member_id], {});
    }

    async get_template(level: any, name: any, team_id?: any, member_id?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "get_template", [level, name, team_id, member_id], {});
    }

    async save_template(level: any, name: any, text: any, team_id?: any, member_id?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "save_template", [level, name, text, team_id, member_id], {});
    }

    async reset_template(level: any, name: any, team_id?: any, member_id?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "reset_template", [level, name, team_id, member_id], {});
    }

    async overridden_count(level: any, team_id?: any, member_id?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "overridden_count", [level, team_id, member_id], {});
    }
}

registerEntity("TeamCatalog", TeamCatalogStore);
