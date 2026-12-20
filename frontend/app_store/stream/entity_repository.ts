import { action, computed, makeObservable, observable } from "mobx";
import { Entity } from "./entity";

type IndexDefs<T> = {[name: string]: (entity: T) => string};

export class EntityRepository<EntityInterface, E extends Entity<EntityInterface> = Entity<EntityInterface>> {
    readonly primaryKey: string;
    protected byPrimaryKey: {[key: string]: E};
    byIndex: {[name: string]: {[key: string]: E[]}};
    isFrozen: boolean = false;
    timeDiff: number = 0;
    // The last entity the server reported it couldn't apply (stream push `errors`); its local change was dropped.
    lastSyncError: { id: string; error: string; at: number } | null = null;
    private indexDefs: IndexDefs<EntityInterface>;
    private EntityClass: new (primaryKey: string, localValue: EntityInterface | null, remoteValue: EntityInterface | null, isFrozen?: boolean) => E;

    constructor(primaryKey: string, indexDefs?: IndexDefs<EntityInterface>, EntityClass?: new (...args: any[]) => E) {
        this.primaryKey = primaryKey;
        this.indexDefs = indexDefs || {};
        this.byPrimaryKey = {};
        this.byIndex = {};
        this.EntityClass = (EntityClass || Entity) as any;
        makeObservable<this, "byPrimaryKey">(this, {
            isFrozen: observable,
            lastSyncError: observable.ref,
            byPrimaryKey: observable.deep,
            byIndex: observable.deep,
            all: computed,
            active: computed,
            changed: computed,
            addRemote: action,
            save: action,
            delete: action,
            freeze: action,
            reset: action,
            clear: action,
            rejectChange: action,
            clearSyncError: action
        });
        this.clear();
    }

    setTimeDiff(value: number) {
        this.timeDiff = value;
    }

    get all(): E[] {
        return Object.values(this.byPrimaryKey).filter(x => !x.isFuture) as E[];
    }

    get active(): E[] {
        return this.all.filter(x => !x.isDeleted);
    }

    get changed(): E[] {
        return this.all.filter(x => x.isChanged);
    }

    addRemote(entity: EntityInterface): E {
        const pk = (entity as any)[this.primaryKey] as string;
        let existingEntity = this.byPrimaryKey[pk];

        if (existingEntity !== undefined && existingEntity.remoteValue !== null) {
            for (const [name, keyFunc] of Object.entries(this.indexDefs)) {
                const oldKey = keyFunc(existingEntity.remoteValue);
                const arr = this.byIndex[name][oldKey];
                if (arr) {
                    const i = arr.indexOf(existingEntity);
                    if (i !== -1) arr.splice(i, 1);
                    if (arr.length === 0) delete this.byIndex[name][oldKey];
                }
            }
        }

        if (existingEntity === undefined) {
            existingEntity = this.createEntity(null, entity, this.isFrozen);
            this.byPrimaryKey[pk] = existingEntity;
        }
        existingEntity.updateRemote(entity, this.isFrozen);

        for (const [name, keyFunc] of Object.entries(this.indexDefs)) {
            const newKey = keyFunc(entity);
            if (!this.byIndex[name][newKey]) this.byIndex[name][newKey] = [];
            this.byIndex[name][newKey].push(existingEntity);
        }

        return existingEntity;
    }

    getByIndex(indexName: string, key: string): E[] {
        return this.byIndex[indexName]?.[key] ?? [];
    }

    get(primaryKey: string): E | null {
        return this.byPrimaryKey[primaryKey] || null;
    }

    save(entity: E): E {
        const primaryKey = (entity as any)[this.primaryKey] as string;
        let stored = this.byPrimaryKey[primaryKey];
        if (stored === undefined) {
            stored = this.createEntity(entity.localValue, entity.remoteValue);
            this.byPrimaryKey[primaryKey] = stored;
        }
        if (entity.localValue) {
            stored.update(entity.localValue);
        }
        return stored;
    }

    delete(primaryKey: string): void {
        const entity = this.byPrimaryKey[primaryKey];
        if (entity) {
            entity.delete();
        }
    }

    /** The server couldn't apply this entity's change and doesn't know its stored state (e.g. the owning
     *  service is down): drop the local change, so the entity shows the streamed value again. */
    rejectChange(primaryKey: string, error: string) {
        const entity = this.byPrimaryKey[primaryKey];
        if (entity) {
            entity.revert();
            if (entity.isOrphan) delete this.byPrimaryKey[primaryKey];
        }
        this.lastSyncError = { id: primaryKey, error, at: Date.now() };
    }

    clearSyncError() {
        this.lastSyncError = null;
    }

    clear() {
        this.byPrimaryKey = {};
        this.byIndex = Object.fromEntries(Object.keys(this.indexDefs).map(name => [name, {}]));
        this.isFrozen = false;
    }

    freeze() {
        this.isFrozen = true;
    }

    reset() {
        for (let entity of this.all.filter(x => x.isChanged || x.isPending)) {
            entity.revert();
        }
        for (const [key, entity] of Object.entries(this.byPrimaryKey)) {
            if (entity.isOrphan) {
                delete this.byPrimaryKey[key]
            }
        }
        this.isFrozen = false;
    }

    // Server-aligned "now" in seconds; reads timeDiff on every call so entities pick up re-syncs.
    private readonly now = (): number => (Date.now() + this.timeDiff) / 1000;

    // Single construction point so every entity gets the repository clock.
    private createEntity(localValue: EntityInterface | null, remoteValue: EntityInterface | null, isFrozen?: boolean): E {
        const entity = new this.EntityClass(this.primaryKey, localValue, remoteValue, isFrozen);
        entity.clock = this.now;
        return entity;
    }
}
