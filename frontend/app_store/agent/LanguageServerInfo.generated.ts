// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.shared.types.language_server.LanguageServerInfo

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface LanguageServerInfoData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "LanguageServerInfo";
    id: string;
    name: string;
    version: string;
    description: string;
    homepage: string;
    languages: string[];
    source: string;
    installable: boolean;
    unsupported_reason: string | null;
}

export class LanguageServerInfoStore {
    readonly _entity_class_name = "LanguageServerInfo" as const;
    id: string;
    name: string;
    version: string;
    description: string;
    homepage: string;
    languages: string[];
    source: string;
    installable: boolean;
    unsupported_reason: string | null;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: LanguageServerInfoData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.id = wrapEntity(data.id, transport, [...chainPath, "id"]);
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]);
        this.version = wrapEntity(data.version, transport, [...chainPath, "version"]);
        this.description = wrapEntity(data.description, transport, [...chainPath, "description"]);
        this.homepage = wrapEntity(data.homepage, transport, [...chainPath, "homepage"]);
        this.languages = wrapEntity(data.languages, transport, [...chainPath, "languages"]);
        this.source = wrapEntity(data.source, transport, [...chainPath, "source"]);
        this.installable = wrapEntity(data.installable, transport, [...chainPath, "installable"]);
        this.unsupported_reason = wrapEntity(data.unsupported_reason, transport, [...chainPath, "unsupported_reason"]) ?? null;
        makeObservable(this, {
            id: observable,
            name: observable,
            version: observable,
            description: observable,
            homepage: observable,
            languages: observable,
            source: observable,
            installable: observable,
            unsupported_reason: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("LanguageServerInfo", LanguageServerInfoStore);
