import { makeAutoObservable } from "mobx";

/** State of the recorder UI; the recording engine writes it, views only read it. */
class RecorderStore {
    recording = false;
    markFormOpen = false;
    markTitle = "";
    markTaskId = "";
    marksSent = 0;
    sendFailed = false;

    constructor() {
        makeAutoObservable(this);
    }

    setRecording(value: boolean) { this.recording = value; }
    setSendFailed(value: boolean) { this.sendFailed = value; }
    openMarkForm() { this.markFormOpen = true; }
    closeMarkForm() { this.markFormOpen = false; this.markTitle = ""; this.markTaskId = ""; }
    setMarkTitle(value: string) { this.markTitle = value; }
    setMarkTaskId(value: string) { this.markTaskId = value; }
    markSaved() { this.marksSent += 1; this.closeMarkForm(); }
}

export const recorderStore = new RecorderStore();
