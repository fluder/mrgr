// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.jail_settings.JailEngineInfo

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface JailEngineInfoData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "JailEngineInfo";
    id: string;
    name: string;
    available: boolean;
    reason: string;
    isolated: boolean;
    fs_model: string;
    domain_allowlist: boolean;
    private_range_block: boolean;
    per_path_sockets: boolean;
    port_access: boolean;
    enter: string;
    pid_isolation: boolean;
    browsers: boolean;
}

export class JailEngineInfoStore {
    readonly _entity_class_name = "JailEngineInfo" as const;
    id: string;
    name: string;
    available: boolean;
    reason: string;
    isolated: boolean;
    fs_model: string;
    domain_allowlist: boolean;
    private_range_block: boolean;
    per_path_sockets: boolean;
    port_access: boolean;
    enter: string;
    pid_isolation: boolean;
    browsers: boolean;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: JailEngineInfoData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.id = wrapEntity(data.id, transport, [...chainPath, "id"]);
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]);
        this.available = wrapEntity(data.available, transport, [...chainPath, "available"]);
        this.reason = wrapEntity(data.reason, transport, [...chainPath, "reason"]);
        this.isolated = wrapEntity(data.isolated, transport, [...chainPath, "isolated"]);
        this.fs_model = wrapEntity(data.fs_model, transport, [...chainPath, "fs_model"]);
        this.domain_allowlist = wrapEntity(data.domain_allowlist, transport, [...chainPath, "domain_allowlist"]);
        this.private_range_block = wrapEntity(data.private_range_block, transport, [...chainPath, "private_range_block"]);
        this.per_path_sockets = wrapEntity(data.per_path_sockets, transport, [...chainPath, "per_path_sockets"]);
        this.port_access = wrapEntity(data.port_access, transport, [...chainPath, "port_access"]);
        this.enter = wrapEntity(data.enter, transport, [...chainPath, "enter"]);
        this.pid_isolation = wrapEntity(data.pid_isolation, transport, [...chainPath, "pid_isolation"]);
        this.browsers = wrapEntity(data.browsers, transport, [...chainPath, "browsers"]);
        makeObservable(this, {
            id: observable,
            name: observable,
            available: observable,
            reason: observable,
            isolated: observable,
            fs_model: observable,
            domain_allowlist: observable,
            private_range_block: observable,
            per_path_sockets: observable,
            port_access: observable,
            enter: observable,
            pid_isolation: observable,
            browsers: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("JailEngineInfo", JailEngineInfoStore);
