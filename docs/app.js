'use strict';
const form = document.querySelector('form');
const statusText = document.querySelector('#status');
const downloads = document.querySelector('#downloads');
const urls = [];
form.addEventListener('submit', event => {
  event.preventDefault();
  const groups = ['disc1', 'disc2'].map(id => Array.from(document.getElementById(id).files));
  const button = form.querySelector('button');
  button.disabled = true;
  downloads.replaceChildren();
  urls.splice(0).forEach(url => URL.revokeObjectURL(url));
  const worker = new Worker('worker.js');
  function stop(message) {
    statusText.textContent = message;
    button.disabled = false;
    worker.terminate();
  }
  worker.onerror = event => stop(event.message);
  worker.onmessage = ({data}) => {
    if (data.error) return stop(data.error);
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
    stop('Both discs passed SHA-256 verification. Save each BIN and CUE together in a separate folder.');
  };
  statusText.textContent = 'Reading disc folders…';
  worker.postMessage(groups);
});
