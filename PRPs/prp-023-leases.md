## FEATURE: One run, one host: runs live in a store behind an interface, held by leases, and every write is fenced

## OBJECTIVE
Two hosts, or one host and a copy of it, can no longer both answer the same run:

```
host A: answer refund 1 true      → holds the lease (token 7), records the refund's intent, pauses
        … A's lease expires …
host B: answer refund 1 true      → takes the lease (token 8), sends the refund, finishes it
host A: wakes, records the answer → refused: the run is held by B now (token 8); A sends nothing
```

and a real database can later take the place of today's stores without any change to diesel's
code: everything above is written against a two-operation interface.

## CONTEXT
- Read first: DURABILITY.md P9 and G7, L5 (leases and fencing) and L6; THOUGHT_EXPERIMENTS.md
  section 1 (C1–C3); Kleppmann on fencing tokens; decisions 21, 22 and 27.
- **The user's condition:** a real store later must not mean changing this code. So all of it
  depends on one interface, `Store`, with two operations any database has: read a record with its
  version, and write it only if the version is still the one read (compare-and-set, as in
  `UPDATE … WHERE version = ?`). Two implementations come with it: an in-memory store, for tests
  and the simulator, and a folder store in the example host, which makes compare-and-set atomic
  across processes with a lock folder (`make_dir` fails if the folder exists).
- Adds `src/store.la` (the interface and the in-memory store), `src/runs.la` (runs in a store,
  leases, fenced writes), `test/lease_test.la`; changes `examples/host.la`.
- Depends on decisions 15–30, all resolved.

## REQUIREMENTS

### Must Do
- **`Store`,** an interface:
  - `get(self, key): Option<Stored>`, `Stored { bytes: u8[], version: i64 }`;
  - `put_if(mut self, key, bytes, expected: i64): Result<i64, Conflict>`: writes when the
    record's version is `expected` (0 for "doesn't exist"), and returns the new version; otherwise
    `Conflict` with the version found.
- **`MemoryStore`,** implementing `Store` in memory.
- **A run's record** in the store, one key per run: the lease (holder, token, until), the saved run
  and the journal, written together, so one compare-and-set covers all three.
- **Leases:** `runs.acquire(store, run, holder, now, length)` takes the lease when it is free,
  expired, or already the holder's, with a token one higher than the last ever given for that run;
  otherwise `Busy(holder, until)`. A lease lasts `length` seconds from the time it was taken.
- **Fencing:** every write of a run's record names the token the writer holds, and is a
  compare-and-set on the version it read: a writer whose lease was taken over finds either a
  newer version or a higher token, and its write is refused (`Fenced(token_now)`), so it records
  nothing and, since the journal is written before every send, sends nothing.
- **`runs.start`, `runs.answer`, `runs.tick`, `runs.check`:** the host functions of decisions
  22–29, over a store: take the lease, read the record, do the work with `host`, write the record
  fenced, release the lease. `Refusal` gains `Busy` and `Fenced`.
- **The example host** keeps runs in a folder store (`RUN.record`, with `RUN.lock` while writing),
  names itself by its process (`DIESEL_HOST` or a default), and takes a lease of five minutes per
  command.
- **A race test** walks two hosts through every interleaving of their steps on one run (take the
  lease, read, record the intent, send, record the answer), with the first host's lease expiring
  in between, and checks the world: no effect sent by a host that had lost its lease after its
  lease was taken, and each keyed effect done once.

### Must NOT Do
- **No real database,** and no change to `journal`, `host` or the VM for one: the interface is the
  seam.
- **No renewing a lease mid-command:** a command takes it and releases it; a command longer than
  its lease is fenced.
- **No fencing on the other side:** most remote services don't check tokens. A worker that passed
  the journal before losing its lease may still send; keyed effects are deduplicated by their key,
  and irreversible ones may go twice, which P9 records as the remaining exposure.
- **No simulator races yet:** the race test walks interleavings by hand; races in the simulator come
  with a later PRP if they're needed.

## DESIGN
- **One record per run:** the lease, the run and the journal change together, so a single
  compare-and-set orders every writer, and a stale writer can't write half of them.
- **Tokens only grow:** the record keeps the highest token ever given, so a host can never get back
  a token a newer holder has had.
- **The folder store's lock** is held only for the moment of a compare-and-set, never across a
  command; a host that dies holding it leaves a lock folder a person must remove, documented.

## TESTS
- [ ] `test/lease_test.la`: `MemoryStore` compare-and-set; acquiring a free, held, expired and own
      lease; tokens only grow; a fenced write after a takeover; `runs.answer` refused as `Busy`
      while another holds the run; the race test's interleavings.
- [ ] `test/host_test.la`: the existing host tests still pass through `host`; one more through
      `runs` with a `MemoryStore`.

## ACCEPTANCE
- [ ] By hand: two terminals with different `DIESEL_HOST` answer the same run; the second is told
      the run is busy.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated
- [ ] DECISIONS.md: a decision for the store interface, leases and fencing.

## CALLS MADE IN DISCOVERY (for review)
- **The interface is two operations,** the least a real database must offer, so swapping one in
  changes nothing above it.
- **Lease, run and journal in one record,** fenced by one compare-and-set.
- **A lease per command,** taken and released, not held across waits: a run waiting days holds
  nothing.
- **A lock folder** makes the folder store's compare-and-set atomic across processes.
