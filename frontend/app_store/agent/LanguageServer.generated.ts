// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.language_server.language_server_catalog.LanguageServer

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { LanguageServerInfoData, LanguageServerInfoStore } from "./LanguageServerInfo.generated";

export interface LanguageServerData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "LanguageServer";
    info: LanguageServerInfoData;
    status: string;
    error: string | null;
    log: string;
    installed_version: string | null;
    ignored_codes: number[];
}

export class LanguageServerStore {
    readonly _entity_class_name = "LanguageServer" as const;
    info: LanguageServerInfoStore;
    status: string;
    error: string | null;
    log: string;
    installed_version: string | null;
    ignored_codes: number[];
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: LanguageServerData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.info = wrapEntity(data.info, transport, [...chainPath, "info"]);
        this.status = wrapEntity(data.status, transport, [...chainPath, "status"]);
        this.error = wrapEntity(data.error, transport, [...chainPath, "error"]) ?? null;
        this.log = wrapEntity(data.log, transport, [...chainPath, "log"]);
        this.installed_version = wrapEntity(data.installed_version, transport, [...chainPath, "installed_version"]) ?? null;
        this.ignored_codes = wrapEntity(data.ignored_codes, transport, [...chainPath, "ignored_codes"]);
        makeObservable(this, {
            info: observable,
            status: observable,
            error: observable,
            log: observable,
            installed_version: observable,
            ignored_codes: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("LanguageServer", LanguageServerStore);
