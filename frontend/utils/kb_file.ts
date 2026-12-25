import { t } from "@/i18n";

// A knowledge file picked from the computer. The types besides the extensions keep phones from greying it out.
export const KB_FILE_ACCEPT = ".yaml,.yml,application/yaml,application/x-yaml,text/yaml,text/x-yaml,text/plain";

// The backend's limit, checked here too so that a huge file is not sent at all.
const MAX_BYTES = 1024 * 1024;

export async function readKbFile(file: File): Promise<string> {
    if (file.size > MAX_BYTES) throw new Error(t("kb_too_large"));
    return file.text();
}
