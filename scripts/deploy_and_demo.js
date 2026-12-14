// Deploy EvidenceClaimEscrow to GenLayer Studionet and run a full demo:
// create escrow -> beneficiary submits evidence -> adjudicate (consensus).
// Usage: AGENT_KEY_FILE=/path/to/keyfile node scripts/deploy_and_demo.js
// The key file is read locally and never printed. Testnet GEN only.
const fs = require('fs');
const path = require('path');
const { createClient, createAccount } = require('genlayer-js');
const { TransactionStatus } = require('genlayer-js/types');
const { studionet } = require('genlayer-js/chains');

const EVIDENCE_URL = process.env.EVIDENCE_URL || 'https://github.com/bridgehell/genlayer-claim-escrow';
const CRITERIA =
  'The evidence page is the GitHub repository of EvidenceClaimEscrow, a GenLayer ' +
  'Intelligent Contract, and its README explains the escrow state machine and ' +
  'how validator consensus grades evidence.';

async function wait(client, hash, label) {
  const receipt = await client.waitForTransactionReceipt({
    hash, status: TransactionStatus.ACCEPTED, retries: 120, interval: 3000,
  });
  console.log(label, 'tx:', hash, 'status:', receipt.statusName || receipt.status);
  return receipt;
}

(async () => {
  const keyFile = process.env.AGENT_KEY_FILE;
  if (!keyFile) throw new Error('set AGENT_KEY_FILE');
  const pk = fs.readFileSync(keyFile, 'utf8').trim();
  const sponsor = createAccount(pk.startsWith('0x') ? pk : '0x' + pk);
  const client = createClient({ chain: studionet, account: sponsor });
  console.log('sponsor:', sponsor.address);
  console.log('balance GEN:', Number(await client.getBalance({ address: sponsor.address })) / 1e18);

  let address = process.env.CONTRACT_ADDRESS;
  let deployHash = process.env.DEPLOY_TX;
  if (!address) {
    const code = fs.readFileSync(
      path.join(__dirname, '..', 'contracts', 'evidence_claim_escrow.py'), 'utf8');
    const deployFees = await client.estimateTransactionFees();
    deployHash = await client.deployContract({ account: sponsor, code, args: [], fees: deployFees });
    console.log('deploy tx submitted:', deployHash);
    const deployReceipt = await wait(client, deployHash, 'deploy');
    address = deployReceipt.data?.contract_address || deployReceipt.contractAddress || deployReceipt.to;
  }
  console.log('contract:', address);
  if (!address) throw new Error('no contract address in receipt');

  // Ephemeral beneficiary so the demo can exercise the full lifecycle.
  const beneficiary = createAccount();
  console.log('beneficiary (ephemeral):', beneficiary.address);
  // Fund beneficiary for its submit_claim fee via a plain transfer write:
  // use the escrow itself? No — send GEN with a raw transaction if supported.
  try {
    const fundHash = await client.sendTransaction({
      account: sponsor, to: beneficiary.address, value: 5n * 10n ** 16n,
    });
    await wait(client, fundHash, 'fund beneficiary');
  } catch (e) {
    console.log('funding beneficiary failed:', e.message);
  }

  const deadline = Math.floor(Date.now() / 1000) + 7 * 24 * 3600;
  let fees = await client.estimateTransactionFeesForWrite({
    account: sponsor, address, functionName: 'create_escrow',
    args: [beneficiary.address, CRITERIA, deadline], value: 10n ** 16n,
  });
  const createHash = await client.writeContract({
    account: sponsor, address, functionName: 'create_escrow',
    args: [beneficiary.address, CRITERIA, deadline], value: 10n ** 16n, fees,
  });
  await wait(client, createHash, 'create_escrow');
  console.log('escrow:', await client.readContract({ address, functionName: 'get_escrow', args: ['1'] }));

  const benClient = createClient({ chain: studionet, account: beneficiary });
  fees = await benClient.estimateTransactionFeesForWrite({
    account: beneficiary, address, functionName: 'submit_claim',
    args: ['1', EVIDENCE_URL, 'Repository delivered with README and tests.'],
  });
  const claimHash = await benClient.writeContract({
    account: beneficiary, address, functionName: 'submit_claim',
    args: ['1', EVIDENCE_URL, 'Repository delivered with README and tests.'], fees,
  });
  await wait(benClient, claimHash, 'submit_claim');

  fees = await client.estimateTransactionFeesForWrite({
    account: sponsor, address, functionName: 'adjudicate', args: ['1'],
  });
  const adjHash = await client.writeContract({
    account: sponsor, address, functionName: 'adjudicate', args: ['1'], fees,
  });
  await wait(client, adjHash, 'adjudicate');
  console.log('final escrow:', await client.readContract({ address, functionName: 'get_escrow', args: ['1'] }));
  console.log('stats:', await client.readContract({ address, functionName: 'get_stats', args: [] }));
  console.log('beneficiary balance GEN:',
    Number(await client.getBalance({ address: beneficiary.address })) / 1e18);
  fs.writeFileSync(path.join(__dirname, '..', 'deployment.json'), JSON.stringify({
    contract: address, deploy_tx: deployHash, create_tx: createHash,
    claim_tx: claimHash, adjudicate_tx: adjHash,
    beneficiary: beneficiary.address, evidence_url: EVIDENCE_URL,
    at: new Date().toISOString(),
  }, null, 2));
})().catch((e) => { console.error('ERR', e.message); process.exit(1); });
