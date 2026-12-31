// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.session.Session

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { ProjectData, ProjectStore } from "./Project.generated";
import { ManagedRepositorySessionData, ManagedRepositorySessionStore } from "./ManagedRepositorySession.generated";
import { PhysicalRepositoryData, PhysicalRepositoryStore } from "./PhysicalRepository.generated";
import { SandboxContainerData, SandboxContainerStore } from "./SandboxContainer.generated";
import { SandboxData, SandboxStore } from "./Sandbox.generated";
import { SSHKeysCatalogData, SSHKeysCatalogStore } from "./SSHKeysCatalog.generated";
import { HarnessCatalogData, HarnessCatalogStore } from "./HarnessCatalog.generated";
import { LanguageServerCatalogData, LanguageServerCatalogStore } from "./LanguageServerCatalog.generated";
import { JailSettingsData, JailSettingsStore } from "./JailSettings.generated";
import { TeamCatalogData, TeamCatalogStore } from "./TeamCatalog.generated";
import { CloneCatalogData, CloneCatalogStore } from "./CloneCatalog.generated";

export interface SessionData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "Session";
    project: ProjectData | null;
    container: ManagedRepositorySessionData | PhysicalRepositoryData | SandboxContainerData | null;
    task_history_lazy: boolean;
    task_texts_lazy: boolean;
    root_sandbox: SandboxData;
    vault_sandbox: SandboxData;
    ssh_keys: SSHKeysCatalogData;
    harnesses: HarnessCatalogData;
    language_servers: LanguageServerCatalogData;
    jail: JailSettingsData;
    teams: TeamCatalogData;
    clones: CloneCatalogData;
}

export class SessionStore {
    readonly _entity_class_name = "Session" as const;
    project: ProjectStore | null;
    container: ManagedRepositorySessionStore | PhysicalRepositoryStore | SandboxContainerStore | null;
    task_history_lazy: boolean;
    task_texts_lazy: boolean;
    root_sandbox: SandboxStore;
    vault_sandbox: SandboxStore;
    ssh_keys: SSHKeysCatalogStore;
    harnesses: HarnessCatalogStore;
    language_servers: LanguageServerCatalogStore;
    jail: JailSettingsStore;
    teams: TeamCatalogStore;
    clones: CloneCatalogStore;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: SessionData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.project = wrapEntity(data.project, transport, [...chainPath, "project"]) ?? null;
        this.container = wrapEntity(data.container, transport, [...chainPath, "container"]) ?? null;
        this.task_history_lazy = wrapEntity(data.task_history_lazy, transport, [...chainPath, "task_history_lazy"]);
        this.task_texts_lazy = wrapEntity(data.task_texts_lazy, transport, [...chainPath, "task_texts_lazy"]);
        this.root_sandbox = wrapEntity(data.root_sandbox, transport, [...chainPath, "root_sandbox"]);
        this.vault_sandbox = wrapEntity(data.vault_sandbox, transport, [...chainPath, "vault_sandbox"]);
        this.ssh_keys = wrapEntity(data.ssh_keys, transport, [...chainPath, "ssh_keys"]);
        this.harnesses = wrapEntity(data.harnesses, transport, [...chainPath, "harnesses"]);
        this.language_servers = wrapEntity(data.language_servers, transport, [...chainPath, "language_servers"]);
        this.jail = wrapEntity(data.jail, transport, [...chainPath, "jail"]);
        this.teams = wrapEntity(data.teams, transport, [...chainPath, "teams"]);
        this.clones = wrapEntity(data.clones, transport, [...chainPath, "clones"]);
        makeObservable(this, {
            project: observable,
            container: observable,
            task_history_lazy: observable,
            task_texts_lazy: observable,
            root_sandbox: observable,
            vault_sandbox: observable,
            ssh_keys: observable,
            harnesses: observable,
            language_servers: observable,
            jail: observable,
            teams: observable,
            clones: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async reconcile(data: Record<string, any>): Promise<any> {
        return callRpc(this._transport, this._chainPath, "reconcile", [data], {});
    }

    async set_task_history_lazy(enabled?: boolean): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_task_history_lazy", [enabled], {});
    }

    async set_task_texts_lazy(enabled?: boolean): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_task_texts_lazy", [enabled], {});
    }

    async select_project(path: string): Promise<any> {
        return callRpc(this._transport, this._chainPath, "select_project", [path], {});
    }

    async select_managed_project(repo_url: string, ssh_key?: string | null, create?: boolean, clone?: boolean): Promise<any> {
        return callRpc(this._transport, this._chainPath, "select_managed_project", [repo_url, ssh_key, create, clone], {});
    }

    async managed_remotes(repo_urls: string[]): Promise<any> {
        return callRpc(this._transport, this._chainPath, "managed_remotes", [repo_urls], {});
    }

    async managed_repo_url_for(path: string): Promise<any> {
        return callRpc(this._transport, this._chainPath, "managed_repo_url_for", [path], {});
    }

    async new_project_url(name: string): Promise<any> {
        return callRpc(this._transport, this._chainPath, "new_project_url", [name], {});
    }

    async close(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "close", [], {});
    }

    async unselect_project(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "unselect_project", [], {});
    }
}

registerEntity("Session", SessionStore);
