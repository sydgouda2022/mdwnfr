// Direct script runs exercise all declared engines. CI runs one job per engine.
const selected = (process.env.MDWNFR_QA_ENGINES || 'chromium,webkit').split(',');
for (const name of selected) {
  if (!['chromium', 'webkit'].includes(name)) throw new Error('Unknown browser engine '+name);
}
export function exercise(engine) {
  const name = engine.name();
  if (!selected.includes(name)) return false;
  console.log('Testing', name);
  return true;
}
