import * as monaco from 'monaco-editor';

// Single counter for every model URI this component creates. Monaco's ModelService
// rejects a URI that's already registered, so editor setup and the sync autorun
// must never mint the same `inmemory://editor/N` from separate counters.
let _modelSeq = 0;
export const nextModelUri = () => monaco.Uri.parse(`inmemory://editor/${++_modelSeq}.tsx`);
