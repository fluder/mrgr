// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.code_search.code_search_context.CodeSearchContext

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { LanguageServerRunData, LanguageServerRunStore } from "./LanguageServerRun.generated";

export interface CodeSearchContextData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "CodeSearchContext";
    servers: Record<string, LanguageServerRunData>;
}

export class CodeSearchContextStore {
    readonly _entity_class_name = "CodeSearchContext" as const;
    servers: Record<string, LanguageServerRunStore>;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: CodeSearchContextData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.servers = Object.fromEntries(
            Object.entries(data.servers ?? {}).map(([key, val]) => [
                key, wrapEntity(val, transport, [...chainPath, "servers", key]),
            ])
        ) as Record<string, LanguageServerRunStore>;
        makeObservable(this, {
            servers: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async search(query: any, case_sensitive?: any, regex?: any, limit?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "search", [query, case_sensitive, regex, limit], {});
    }

    async definition(file: any, line: any, column: any, text?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "definition", [file, line, column, text], {});
    }

    async watch_diagnostics(file: any, text?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "watch_diagnostics", [file, text], {});
    }

    async unwatch_diagnostics(file: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "unwatch_diagnostics", [file], {});
    }

    async retry_server(server_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "retry_server", [server_id], {});
    }

    async server_log(server_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "server_log", [server_id], {});
    }

    async resolve(texts: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "resolve", [texts], {});
    }
}

registerEntity("CodeSearchContext", CodeSearchContextStore);
