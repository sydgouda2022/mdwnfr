// A worker reply belongs to one document, revision and render generation.
// A conflict can trigger one full resynchronization per current revision.
export function createLayoutDetailGuard(snapshot, resynchronize) {
  let repairedId = null;
  let repairedRevision = null;

  function current(id, revision, generation) {
    const state = snapshot();
    return Boolean(state.visible && state.document && state.layout &&
      state.document.id === id && state.document.revision === revision &&
      state.layout.document_id === id && state.layout.revision === revision &&
      state.generation === generation);
  }

  function recover(id, revision, generation, error) {
    if (error?.code !== 'LayoutRevisionConflict' || !current(id, revision, generation)) return false;
    if (repairedId === id && repairedRevision === revision) return false;
    repairedId = id;
    repairedRevision = revision;
    resynchronize();
    return true;
  }

  function clear() {
    repairedId = null;
    repairedRevision = null;
  }
  return {current, recover, clear};
}
