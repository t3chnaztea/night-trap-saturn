'use strict';
const form = document.querySelector('form');
const statusText = document.querySelector('#status');
const errorBox = document.querySelector('#error');
const notice = document.querySelector('#notice');
const downloads = document.querySelector('#downloads');
const button = form.querySelector('button');
const PE = window.PatcherErrors, Inputs = window.NightTrapInputs;
const urls = [];
let worker = null;
let blocked = false;
Inputs.configure();

function clearError() { errorBox.hidden = true; errorBox.replaceChildren(); }
function reset() {
  button.disabled = blocked;
  if (worker) worker.terminate();
  worker = null;
}
function showError(error, ctx) {
  statusText.textContent = '';
  PE.render(PE.fromException(error, ctx), errorBox, ctx);
  reset();
}
PE.install(errorBox, reset);

const env = Inputs.environment();
if (env) {
  PE.render(env, notice);
  blocked = !env.warning;
  button.disabled = blocked;
}

// Format, folder and CUE checks run on pick, before any hashing.
['disc1', 'disc2'].forEach((id, index) => {
  document.getElementById(id).addEventListener('change', async event => {
    clearError();
    try {
      Inputs.configure();
      await Inputs.precheck(event.target.files, index + 1);
    } catch (error) { PE.render(PE.fromException(error), errorBox); }
  });
});

form.addEventListener('submit', event => {
  event.preventDefault();
  const groups = ['disc1', 'disc2'].map(id => Array.from(document.getElementById(id).files));
  button.disabled = true;
  clearError();
  downloads.replaceChildren();
  urls.splice(0).forEach(url => URL.revokeObjectURL(url));
  worker = new Worker('worker.js');
  worker.onerror = event => {
    event.preventDefault();
    showError(event.error || {name: 'Error', message: event.message || 'Worker failed to start'});
  };
  worker.onmessage = ({data}) => {
    if (data.error) return showError(data.error);
    if (!data.discs) {
      statusText.textContent = data.status;
      return;
    }
    data.discs.forEach((disc, index) => {
      const section = document.createElement('div');
      const title = document.createElement('h2');
      title.textContent = 'Disc ' + (index + 1);
      section.append(title);
      for (const [extension, blob] of Object.entries(disc)) {
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        urls.push(link.href);
        link.download = 'night-trap.' + extension;
        link.textContent = 'Download ' + extension.toUpperCase();
        section.append(link);
      }
      downloads.append(section);
    });
    statusText.textContent = 'Both discs passed SHA-256 verification. Save each BIN and CUE together in a separate folder.';
    reset();
  };
  statusText.textContent = 'Reading disc folders…';
  worker.postMessage(groups);
});
