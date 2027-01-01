// Opens the Research Lab workspace. The workspace code is imported on first use
// so it costs nothing at startup and adds no work while the lab is closed.

let loading = null;

export function toggleResearchLab() {
  loading ??= import('../research-lab/research-lab.js');
  return loading.then((mod) => mod.getResearchLab().toggle()).catch((err) => {
    loading = null;
    console.error('Research Lab failed to load:', err);
  });
}
