import { makeAutoObservable, observable } from "mobx";

// App-wide registry of forms with unsaved edits. Forms register while dirty (useUnsavedChanges);
// navigation that would drop them goes through guardLeave(), which asks first.
class UnsavedGuardStore {
    private dirtyForms = observable.set<number>();
    private nextId = 1;
    // The navigation waiting for the user's answer; null = no question open.
    pendingLeave: (() => void) | null = null;

    constructor() {
        makeAutoObservable<UnsavedGuardStore, "nextId" | "dirtyChecks">(this, { nextId: false, dirtyChecks: false });
        window.addEventListener("beforeunload", e => {
            if (!this.isDirty) return;
            e.preventDefault();
            e.returnValue = "";
        });
    }

    // Forms whose dirty state is computed from store data at the moment it is asked (never stale).
    private dirtyChecks = new Map<number, () => boolean>();

    get isDirty(): boolean {
        if (this.dirtyForms.size > 0) return true;
        for (const check of this.dirtyChecks.values()) if (check()) return true;
        return false;
    }

    setDirtyCheck(formId: number, check: (() => boolean) | null) {
        if (check) this.dirtyChecks.set(formId, check);
        else this.dirtyChecks.delete(formId);
    }

    setDirty(formId: number, dirty: boolean) {
        if (dirty) this.dirtyForms.add(formId);
        else this.dirtyForms.delete(formId);
    }

    newFormId(): number {
        return this.nextId++;
    }

    // Runs `leave` now when nothing is dirty, otherwise after the user confirms discarding.
    guardLeave(leave: () => void) {
        if (this.isDirty) this.pendingLeave = leave;
        else leave();
    }

    discardAndLeave() {
        const leave = this.pendingLeave;
        this.pendingLeave = null;
        this.dirtyForms.clear();
        leave?.();
    }

    keepEditing() {
        this.pendingLeave = null;
    }
}

export const unsavedGuard = new UnsavedGuardStore();
