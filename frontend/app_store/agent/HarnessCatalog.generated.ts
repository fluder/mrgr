// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.harness.harness_catalog.HarnessCatalog

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { HarnessInfoData, HarnessInfoStore } from "./HarnessInfo.generated";
import { HarnessData, HarnessStore } from "./Harness.generated";

export interface HarnessCatalogData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "HarnessCatalog";
    available: Record<string, HarnessInfoData>;
    installed: Record<string, HarnessData>;
}

export class HarnessCatalogStore {
    readonly _entity_class_name = "HarnessCatalog" as const;
    available: Record<string, HarnessInfoStore>;
    installed: Record<string, HarnessStore>;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: HarnessCatalogData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.available = Object.fromEntries(
            Object.entries(data.available ?? {}).map(([key, val]) => [
                key, wrapEntity(val, transport, [...chainPath, "available", key]),
            ])
        ) as Record<string, HarnessInfoStore>;
        this.installed = Object.fromEntries(
            Object.entries(data.installed ?? {}).map(([key, val]) => [
                key, wrapEntity(val, transport, [...chainPath, "installed", key]),
            ])
        ) as Record<string, HarnessStore>;
        makeObservable(this, {
            available: observable,
            installed: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async refresh(force?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "refresh", [force], {});
    }

    async install(harness_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "install", [harness_id], {});
    }

    async uninstall(harness_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "uninstall", [harness_id], {});
    }
}

registerEntity("HarnessCatalog", HarnessCatalogStore);
