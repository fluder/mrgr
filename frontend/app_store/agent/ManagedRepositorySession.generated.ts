// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.repository.managed.managed_repository_session.ManagedRepositorySession

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { SandboxData, SandboxStore } from "./Sandbox.generated";
import { ManagedRepositoryWorkspaceData, ManagedRepositoryWorkspaceStore } from "./ManagedRepositoryWorkspace.generated";

export interface ManagedRepositorySessionData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "ManagedRepositorySession";
    sandbox: SandboxData | null;
    path: string;
    workspace: ManagedRepositoryWorkspaceData | null;
    branches: string[];
    active_key: string | null;
    url: string;
    remote_url: string | null;
    earlier_work: boolean;
    engine: string;
}

export class ManagedRepositorySessionStore {
    readonly _entity_class_name = "ManagedRepositorySession" as const;
    sandbox: SandboxStore | null;
    path: string;
    workspace: ManagedRepositoryWorkspaceStore | null;
    branches: string[];
    active_key: string | null;
    url: string;
    remote_url: string | null;
    earlier_work: boolean;
    engine: string;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: ManagedRepositorySessionData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.sandbox = wrapEntity(data.sandbox, transport, [...chainPath, "sandbox"]) ?? null;
        this.path = wrapEntity(data.path, transport, [...chainPath, "path"]);
        this.workspace = wrapEntity(data.workspace, transport, [...chainPath, "workspace"]) ?? null;
        this.branches = wrapEntity(data.branches, transport, [...chainPath, "branches"]);
        this.active_key = wrapEntity(data.active_key, transport, [...chainPath, "active_key"]) ?? null;
        this.url = wrapEntity(data.url, transport, [...chainPath, "url"]);
        this.remote_url = wrapEntity(data.remote_url, transport, [...chainPath, "remote_url"]) ?? null;
        this.earlier_work = wrapEntity(data.earlier_work, transport, [...chainPath, "earlier_work"]);
        this.engine = wrapEntity(data.engine, transport, [...chainPath, "engine"]);
        makeObservable(this, {
            sandbox: observable,
            path: observable,
            workspace: observable,
            branches: observable,
            active_key: observable,
            url: observable,
            remote_url: observable,
            earlier_work: observable,
            engine: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async use_key(name: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "use_key", [name], {});
    }

    async set_remote(remote_url: any, key: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_remote", [remote_url, key], {});
    }

    async remove_remote(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "remove_remote", [], {});
    }

    async select_branch(branch: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "select_branch", [branch], {});
    }

    async refresh_branches(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "refresh_branches", [], {});
    }

    async create_branch(name: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "create_branch", [name], {});
    }

    async set_identity(name: any, email: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_identity", [name, email], {});
    }
}

registerEntity("ManagedRepositorySession", ManagedRepositorySessionStore);
