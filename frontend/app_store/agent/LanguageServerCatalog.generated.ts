// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.language_server.language_server_catalog.LanguageServerCatalog

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { LanguageServerInfoData, LanguageServerInfoStore } from "./LanguageServerInfo.generated";
import { LanguageServerData, LanguageServerStore } from "./LanguageServer.generated";

export interface LanguageServerCatalogData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "LanguageServerCatalog";
    available: Record<string, LanguageServerInfoData>;
    installed: Record<string, LanguageServerData>;
    cache_bytes: number;
    cache_limit_bytes: number;
}

export class LanguageServerCatalogStore {
    readonly _entity_class_name = "LanguageServerCatalog" as const;
    available: Record<string, LanguageServerInfoStore>;
    installed: Record<string, LanguageServerStore>;
    cache_bytes: number;
    cache_limit_bytes: number;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: LanguageServerCatalogData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.available = Object.fromEntries(
            Object.entries(data.available ?? {}).map(([key, val]) => [
                key, wrapEntity(val, transport, [...chainPath, "available", key]),
            ])
        ) as Record<string, LanguageServerInfoStore>;
        this.installed = Object.fromEntries(
            Object.entries(data.installed ?? {}).map(([key, val]) => [
                key, wrapEntity(val, transport, [...chainPath, "installed", key]),
            ])
        ) as Record<string, LanguageServerStore>;
        this.cache_bytes = wrapEntity(data.cache_bytes, transport, [...chainPath, "cache_bytes"]);
        this.cache_limit_bytes = wrapEntity(data.cache_limit_bytes, transport, [...chainPath, "cache_limit_bytes"]);
        makeObservable(this, {
            available: observable,
            installed: observable,
            cache_bytes: observable,
            cache_limit_bytes: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async watch(listener: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "watch", [listener], {});
    }

    async ready_servers(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ready_servers", [], {});
    }

    async install_log(server_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "install_log", [server_id], {});
    }

    async install(server_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "install", [server_id], {});
    }

    async refresh(force?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "refresh", [force], {});
    }

    async set_ignored_codes(server_id: any, codes: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_ignored_codes", [server_id, codes], {});
    }

    async uninstall(server_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "uninstall", [server_id], {});
    }
}

registerEntity("LanguageServerCatalog", LanguageServerCatalogStore);
