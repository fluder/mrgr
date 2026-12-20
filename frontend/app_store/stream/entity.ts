import { action, computed, makeObservable, observable } from "mobx";

// Returns "now" in seconds, aligned to server time. Injected by the owning repository
// (which knows the server time offset); the fallback is the local clock.
export type Clock = () => number;
const localClock: Clock = () => Date.now() / 1000;

export class Entity<EntityInterface> {
    protected primaryKey: string;
    localValue: EntityInterface | null = null;
    remoteValue: EntityInterface | null = null;
    remoteFutureValue: EntityInterface | null = null;
    // Not observable — set once by the repository right after construction.
    clock: Clock = localClock;

    constructor(
        primaryKey: string,
        localValue: EntityInterface | null,
        remoteValue: EntityInterface | null,
        isFrozen = false
    ) {
        this.primaryKey = primaryKey;
        this.localValue = localValue
        if (isFrozen) {
            this.remoteFutureValue = remoteValue;
        } else {
            this.remoteValue = remoteValue;
        }
        makeObservable(this, {
            localValue: observable.deep,
            remoteValue: observable.deep,
            remoteFutureValue: observable.deep,
            value: computed,
            isDeleted: computed,
            isPending: computed,
            isFuture: computed,
            isChanged: computed,
            revert: action,
            update: action,
            updateRemote: action,
            delete: action
        });
    }

    get id() {
        return (this.value as any)[this.primaryKey];
    }

    get value(): EntityInterface {
        return {...(this.localValue || this.remoteValue)} as EntityInterface;
    }

    get isDeleted(): boolean {
        return !!(this.value as any).is_deleted;
    }

    get isChanged(): boolean {
        return this.localValue != null;
    }

    get isPending(): boolean {
        return this.remoteFutureValue != null;
    }

    get isFuture(): boolean {
        return this.localValue == null && this.remoteValue == null && this.remoteFutureValue != null;
    }

    get isOrphan(): boolean {
        return this.localValue == null && this.remoteValue == null && this.remoteFutureValue == null;
    }

    copy(): this {
        const copy = new (this.constructor as any)(this.primaryKey, this.localValue, this.remoteValue) as this;
        copy.clock = this.clock;
        return copy;
    }

    revert() {
        this.localValue = null;
        if (this.isPending) {
            if (this.remoteValue != null) {
                this.remoteValue = this._merge(this.remoteValue, this.remoteFutureValue);
            } else {
                this.remoteValue = this.remoteFutureValue;
            }
            this.remoteFutureValue = null;
        }
    }

    // Every local change is stamped with a fresh, strictly increasing updated_at, so a
    // sync response for an earlier change can never be mistaken for this one. Callers
    // never need to set updated_at themselves (any value they pass is overridden).
    update(value: Partial<EntityInterface>) {
        const base = this.localValue ?? this.remoteValue;
        const prev = (base as any)?.updated_at;
        let updatedAt = this.clock();
        if (typeof prev === "number" && updatedAt <= prev) updatedAt = prev + 1e-6;
        this.localValue = {...base, ...value, updated_at: updatedAt} as EntityInterface;
    }

    updateRemote(value: Partial<EntityInterface>, isFrozen = false) {
        if (isFrozen) {
            if (this.remoteFutureValue) {
                this.remoteFutureValue = this._merge(this.remoteFutureValue, {...this.remoteFutureValue, ...value});
            } else {
                this.remoteFutureValue = {...(this.remoteValue || {}), ...(value as EntityInterface)};
            }
        } else {
            if (this.remoteValue) {
                this.remoteValue = this._merge(this.remoteValue, {...this.remoteValue, ...value})
            } else {
                this.remoteValue = value as EntityInterface;
            }
        }
    }

    delete() {
        (this as any).update({is_deleted: true});
    }

    protected _merge(oldEntity: any, newEntity: any) {
        if (newEntity.updated_at > oldEntity.updated_at) {
            return newEntity;
        } else {
            return oldEntity;
        }
    }
}
