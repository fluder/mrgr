// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.code_search.language_server_run.LanguageServerRun

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { CodeDiagnosticData } from "./CodeDiagnostic.generated";

export interface LanguageServerRunData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "LanguageServerRun";
    server_id: string;
    name: string;
    languages: string[];
    status: string;
    error: string | null;
    diagnostics: Record<string, CodeDiagnosticData[]>;
}

export class LanguageServerRunStore {
    readonly _entity_class_name = "LanguageServerRun" as const;
    server_id: string;
    name: string;
    languages: string[];
    status: string;
    error: string | null;
    diagnostics: Record<string, CodeDiagnosticData[]>;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: LanguageServerRunData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.server_id = wrapEntity(data.server_id, transport, [...chainPath, "server_id"]);
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]);
        this.languages = wrapEntity(data.languages, transport, [...chainPath, "languages"]);
        this.status = wrapEntity(data.status, transport, [...chainPath, "status"]);
        this.error = wrapEntity(data.error, transport, [...chainPath, "error"]) ?? null;
        this.diagnostics = wrapEntity(data.diagnostics, transport, [...chainPath, "diagnostics"]);
        makeObservable(this, {
            server_id: observable,
            name: observable,
            languages: observable,
            status: observable,
            error: observable,
            diagnostics: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async extensions(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "extensions", [], {});
    }

    async symbols(query: any, timeout: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "symbols", [query, timeout], {});
    }
}

registerEntity("LanguageServerRun", LanguageServerRunStore);
