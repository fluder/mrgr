import sleep from "sleep-promise";
import { EntityRepository } from "./entity_repository";
import { performApiRequest } from "@/utils/api";
import { ignoreCancel } from "@/utils/flow";
import { Entity } from "./entity";


export class SyncManager {
    url: string;
    args: any;
    repositoryMapping: {[key: string]: EntityRepository<any>};
    _syncPromise: any = null;

    constructor(
        url: string,
        args: any,
        repositoryMapping: {[key: string]: EntityRepository<any>}
    ) {
        this.url = url;
        this.args = args;
        this.repositoryMapping = repositoryMapping;
    }

    get isSyncing(): boolean {
        for (let repoName in this.repositoryMapping) {
            let repo = this.repositoryMapping[repoName];
            if (repo.changed.length) {
                return true;
            }
        }
        return false;
    }

    async _sync() {
        while (true) {
            let payload: {[key: string]: any[]} = {},
                entities: {[key: string]: {[key: string]: Entity<any>}} = {},
                // localValue object each entity had when sent — update() always replaces it,
                // so identity tells whether the entity was edited while the request was in flight.
                sentValues = new Map<Entity<any>, any>(),
                needSync = false;

            for (let repoName in this.repositoryMapping) {
                let repo = this.repositoryMapping[repoName];
                if (repo.changed.length) {
                    needSync = true;
                    for (let entity of repo.changed) {
                        if (payload[repoName] === undefined) {
                            payload[repoName] = [];
                            entities[repoName] = {};
                        }
                        // updated_at is already stamped by Entity.update() at edit time.
                        sentValues.set(entity, entity.localValue);
                        payload[repoName].push(entity.value);
                        entities[repoName][entity.id] = entity;
                    }
                }
            }
            if (needSync) {
                for (let repoName in entities) {
                    this.repositoryMapping[repoName].freeze();
                }
                try {
                    let response = await performApiRequest(this.url, "POST", payload, this.args);
                    const errors: {[repoName: string]: {id: string, error: string}[]} = response.errors ?? {};
                    for (let repoName in response) {
                        if (repoName === "errors" || !this.repositoryMapping[repoName] || !entities[repoName]) continue;
                        let updatedEntities = response[repoName];
                        for (let updatedEntityData of updatedEntities) {
                            let entity = entities[repoName][updatedEntityData[this.repositoryMapping[repoName].primaryKey]];
                            if (!entity) continue;
                            entity.updateRemote(updatedEntityData, this.repositoryMapping[repoName].isFrozen);
                            // Keep local changes made after this request was sent; they go out next tick.
                            const editedSinceSend = entity.localValue !== sentValues.get(entity);
                            if (!editedSinceSend && updatedEntityData.updated_at >= entity.value.updated_at) {
                                entity.revert();
                            }
                        }
                    }
                    // Not applied and the server doesn't know the stored state: drop the change (unless it
                    // was edited again meanwhile — that newer change goes out next tick).
                    for (let repoName in errors) {
                        const repo = this.repositoryMapping[repoName];
                        if (!repo) continue;
                        for (const { id, error } of errors[repoName]) {
                            const entity = entities[repoName]?.[id];
                            if (entity && entity.localValue !== sentValues.get(entity)) continue;
                            console.warn(`sync: ${repoName} ${id} rejected: ${error}`);
                            repo.rejectChange(id, error);
                        }
                    }
                } catch (e) {
                    console.log(e)
                }
            }
            for (let repoName in this.repositoryMapping) {
                let repo = this.repositoryMapping[repoName];
                if (repo.changed.length == 0) {
                    repo.reset();
                }
            }
            await sleep(2000);
        }
    }

    // Fire and forget: `keepalive` lets the request outlive the page. One repository only,
    // because the browser limits the size of such a request.
    sendOnLeave(repository: EntityRepository<any>) {
        const name = Object.keys(this.repositoryMapping).find(key => this.repositoryMapping[key] === repository);
        if (!name || !repository.changed.length) return;
        const payload = { [name]: repository.changed.map(entity => entity.value) };
        performApiRequest(this.url, "POST", payload, this.args, { keepalive: true }).catch(e => console.log(e));
    }

    start() {
        if (this._syncPromise == null) {
            this._syncPromise = ignoreCancel(this._sync());
        }
    }

    stop() {
        if (this._syncPromise != null) {
            this._syncPromise.cancel();
            this._syncPromise = null;
        }
    }
}
