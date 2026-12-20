// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.tech_debt.tech_debt_context.TechDebtContext

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { TechDebtItemData } from "./TechDebtItem.generated";

export interface TechDebtContextData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "TechDebtContext";
    items: TechDebtItemData[];
    is_scanning: boolean;
    error: string | null;
}

export class TechDebtContextStore {
    readonly _entity_class_name = "TechDebtContext" as const;
    items: TechDebtItemData[];
    is_scanning: boolean;
    error: string | null;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: TechDebtContextData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.items = wrapEntity(data.items, transport, [...chainPath, "items"]);
        this.is_scanning = wrapEntity(data.is_scanning, transport, [...chainPath, "is_scanning"]);
        this.error = wrapEntity(data.error, transport, [...chainPath, "error"]) ?? null;
        makeObservable(this, {
            items: observable,
            is_scanning: observable,
            error: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async refresh(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "refresh", [], {});
    }

    async add_item(file: any, description: any, line?: any, tag?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "add_item", [file, description, line, tag], {});
    }

    async edit_item(item_id: any, description?: any, file?: any, line?: any, tag?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "edit_item", [item_id, description, file, line, tag], {});
    }

    async remove_item(item_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "remove_item", [item_id], {});
    }
}

registerEntity("TechDebtContext", TechDebtContextStore);
