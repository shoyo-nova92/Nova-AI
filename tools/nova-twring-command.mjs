import { createConnection } from 'node:net';
import { setTimeout as delay } from 'node:timers/promises';

async function readRequest() {
  let text = '';
  process.stdin.setEncoding('utf8');
  for await (const chunk of process.stdin) {
    text += chunk;
    if (Buffer.byteLength(text) > 8192) return '';
  }
  return text;
}

function sendTurn(pipe, text) {
  return new Promise((resolve, reject) => {
    const client = createConnection(pipe);
    let reply = '';
    client.setEncoding('utf8');
    let connected = false;
    client.once('connect', () => {
      connected = true;
      client.write(JSON.stringify(text) + '\n');
    });
    client.once('error', (error) => {
      if (!connected && ['EBUSY', 'ENOENT'].includes(error.code)) error.canRetry = true;
      reject(error);
    });
    client.once('close', () => reject(new Error('Nova closed the connection')));
    client.on('data', (data) => {
      reply += data;
      const end = reply.indexOf('\n');
      if (end < 0 && reply.length <= 64 * 1024) return;
      try {
        const answer = JSON.parse(reply.slice(0, end));
        if (typeof answer !== 'string') throw new Error('Invalid Nova reply');
        resolve(answer);
      } catch (error) {
        reject(error);
      } finally {
        client.destroy();
      }
    });
  });
}

async function getReply(pipe, text) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await sendTurn(pipe, text);
    } catch (error) {
      if (!error.canRetry || attempt >= 15) throw error;
      await delay(100);
    }
  }
}

const pipe = process.env.NOVA_TWRING_PIPE;
if (!pipe) {
  console.log('Start Nova on your PC to send it a task.');
} else {
  const text = await readRequest();
  if (!text.trim()) {
    console.log('I did not get a request. Try saying it again in a shorter turn.');
  } else {
    try {
      console.log(await getReply(pipe, text));
    } catch {
      console.log('I could not reach Nova on your PC. Check that its window is still open.');
    }
  }
}
