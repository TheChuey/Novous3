import { navigate } from './shell.js';
import { createPromptStarter } from './prompt_starter.js';

let activeStarter = null;

export function leavePromptCreationView() {
  activeStarter?.dispose();
  activeStarter = null;
}

export function renderPromptCreationView(container) {
  container.innerHTML = `
    <div class="prompt-creation-flow">
      <div class="pc-topbar">
        <h2>Chat Agent</h2>
        <button type="button" class="btn btn-sm" id="pc-squad-development">Squad Development</button>
      </div>
      <div class="pc-layout">
        <aside class="pc-starter-panel" aria-label="Prompt Starter" id="pc-starter-panel"></aside>
      </div>
    </div>`;

  const starterPanel = container.querySelector('#pc-starter-panel');
  const starter = createPromptStarter(starterPanel, { embed: true });
  activeStarter = starter;
  starter.open();

  container.querySelector('#pc-squad-development').addEventListener('click', () => navigate('squad-development'));
}
