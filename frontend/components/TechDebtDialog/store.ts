import { runInAction } from "mobx";
import { initComponentStore } from "@/utils/mobx";
import { activeTechDebt } from "@/app_store/tech_debt";
import type { TechDebtItemData } from "@/app_store/agent/TechDebtItem.generated";

export interface TechDebtDraft {
    itemId: string | null;  // null = adding a new item, else the item being edited
    file: string;
    line: string;  // kept as text while editing; "" or "0" = whole file
    description: string;
}

/** State of the add/edit tech debt dialog; submits to the active container's TechDebtContext. */
export class TechDebtDialogStore {
    draft: TechDebtDraft | null = null;  // null = closed
    isSubmitting: boolean = false;
    error: string | null = null;

    constructor() {
        initComponentStore(this);
    }

    /** Whether items can be added right now (a container with tech debt tracking is open). */
    get isAvailable(): boolean {
        return activeTechDebt() !== null;
    }

    get isEditing(): boolean {
        return !!this.draft?.itemId;
    }

    open(file: string, line: number) {
        this.draft = { itemId: null, file, line: String(line), description: "" };
        this.error = null;
    }

    openEdit(item: TechDebtItemData) {
        this.draft = { itemId: item.id, file: item.file, line: String(item.line), description: item.description };
        this.error = null;
    }

    setLine(value: string) {
        if (this.draft) this.draft.line = value.replace(/\D/g, "");
    }

    setDescription(value: string) {
        if (this.draft) this.draft.description = value;
    }

    cancel() {
        if (this.isSubmitting) return;
        this.draft = null;
        this.error = null;
    }

    get canSubmit(): boolean {
        return !!this.draft && this.draft.description.trim() !== "" && !this.isSubmitting;
    }

    async submit() {
        const draft = this.draft;
        if (!draft || !this.canSubmit) return;
        const techDebt = activeTechDebt();
        if (!techDebt) {
            this.error = "Tech debt tracking is not available for this project";
            return;
        }
        this.isSubmitting = true;
        this.error = null;
        try {
            const line = parseInt(draft.line, 10) || 0;
            const description = draft.description.trim();
            if (draft.itemId) await techDebt.edit_item(draft.itemId, description, undefined, line);
            else await techDebt.add_item(draft.file, description, line);
            runInAction(() => { this.draft = null; });
        } catch (e: any) {
            runInAction(() => { this.error = e?.message ?? "Failed to save tech debt"; });
        } finally {
            runInAction(() => { this.isSubmitting = false; });
        }
    }
}
