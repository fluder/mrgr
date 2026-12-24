// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.project_links.ProjectLink

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface ProjectLinkData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "ProjectLink";
    projects: string[];
    on: boolean;
    limit: number;
    count: number;
}

export class ProjectLinkStore {
    readonly _entity_class_name = "ProjectLink" as const;
    projects: string[];
    on: boolean;
    limit: number;
    count: number;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: ProjectLinkData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.projects = wrapEntity(data.projects, transport, [...chainPath, "projects"]);
        this.on = wrapEntity(data.on, transport, [...chainPath, "on"]);
        this.limit = wrapEntity(data.limit, transport, [...chainPath, "limit"]);
        this.count = wrapEntity(data.count, transport, [...chainPath, "count"]);
        makeObservable(this, {
            projects: observable,
            on: observable,
            limit: observable,
            count: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("ProjectLink", ProjectLinkStore);
