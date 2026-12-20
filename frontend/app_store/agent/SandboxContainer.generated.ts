// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.sandbox_container.SandboxContainer

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { SandboxData, SandboxStore } from "./Sandbox.generated";
import { TechDebtContextData, TechDebtContextStore } from "./TechDebtContext.generated";
import { CodeSearchContextData, CodeSearchContextStore } from "./CodeSearchContext.generated";

export interface SandboxContainerData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "SandboxContainer";
    sandbox: SandboxData;
    tech_debt: TechDebtContextData;
    code_search: CodeSearchContextData;
}

export class SandboxContainerStore {
    readonly _entity_class_name = "SandboxContainer" as const;
    sandbox: SandboxStore;
    tech_debt: TechDebtContextStore;
    code_search: CodeSearchContextStore;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: SandboxContainerData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.sandbox = wrapEntity(data.sandbox, transport, [...chainPath, "sandbox"]);
        this.tech_debt = wrapEntity(data.tech_debt, transport, [...chainPath, "tech_debt"]);
        this.code_search = wrapEntity(data.code_search, transport, [...chainPath, "code_search"]);
        makeObservable(this, {
            sandbox: observable,
            tech_debt: observable,
            code_search: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("SandboxContainer", SandboxContainerStore);
