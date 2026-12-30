import { initComponentStore, noop } from "@/utils/mobx";
import type { ImageResolver } from "@/components/toolkit/ImagePreview/project_image";

export class MdPreviewStore {
    html: string = "";
    fontSize: number = 14;
    // Loads the pictures the file takes from the project; unset: addresses are used as written.
    resolveImage: ImageResolver | undefined = undefined;
    onFontSizeChange: (size: number) => void = noop;

    constructor() {
        initComponentStore(this);
    }
}
