# Write a program

Write a Solana program and the rules it must keep in one `.crust` file. Crust
compiles it and proves the rules on the compiled result, for every possible
input. If a rule can be broken, you get an input that breaks it.

You can do this in your browser: [open the starter in Studio](https://studio.crust.trade/#program=agent_budget).
Or work on your own machine:

```sh
python3 -m pip install z3-solver==5.5.0
./crust new solana-program --out my_program.crust
./crust program my_program.crust --out-dir build
```

`build/` gets the program (`.so`), an Anchor-format IDL and a proof receipt. The
program is written only if everything is proved. `--no-proof` compiles without
proving.

To check a receipt, yours or someone else's, prove the source again and compare:

```sh
./crust program my_program.crust --receipt build/agent_budget.proof.json
```

To do all of this in GitHub Actions and deploy to a test network, see [Build and deploy](deploy-action.md).

## Networks

Solana's System Program account holds 14 bytes of data on devnet and 21 on
mainnet, so an instruction where a wallet sends SOL is compiled and proved
once for each size. That is the default (`--network both`). If a program will
only ever run on one network, say so:

```sh
./crust program my_program.crust --out-dir build --network devnet
```

The build then contains only that network's layout — for the launchpad
example, 12,872 bytes instead of 17,048 — and the proof covers only that
layout; the receipt names the target in its `network` field. The program
stops with error 3 on the other network. The same flag works on
`crust compile --target sbpf-program` and `crust build`.

## Fewer compute units

`--optimize` keeps values in registers instead of loading a field each time you name it, and drops checks that an
earlier `require` already settled:

```sh
./crust program my_program.crust --out-dir build --optimize
```

The proof covers the optimized bytes, and the receipt says `"optimize": true`. Only instructions without branches,
transfers, `muldiv` or `mark` get shorter. The rest compile as before. It is off by default, so existing builds keep
their bytes.

### Fast instructions

Write `fast` in front of an instruction that runs often:

```
fast instruction buy(curve: mut Curve, position: mut Position, buyer: signer, paid: u64, minimum: u64) { ... }
```

With `--optimize` it gets a second, shorter copy at the start of the program. Fast instructions share their account layout
checks. For the rest, the compiler lists your conditions and the final values, then searches for the shortest code: one test can
cover several overflow checks, `muldiv` becomes a short exact division, and almost nothing is copied or read twice. Anything
unusual starts over in the ordinary code, so results and error codes stay the same, and the proof covers both copies. On the
[launchpad](../examples/launchpad/README.md) a buy went from 230 to 117 compute units.

It handles program accounts (`mut`, or read-only), signers and wallets. The body may use `let`, `require` with `&&`, sums,
differences, division by a constant, `muldiv`, functions without branches, `send` from a program account, and one `if`
at the end. Anything else keeps only its ordinary code. The program gets larger, and a call that starts over costs more, so mark
only what runs often. Put the most frequent one first. Without `--optimize`, `fast` changes nothing.

## An example

This is the starter, a spending limit for an AI agent, slightly shortened. The
full file is [`agent_budget.crust`](../examples/programs/agent_budget.crust).

```
program agent_budget;

account Budget {
    owner: key,
    agent: key,
    limit: u64,
    spent: u64,

    always spent <= limit;
    always owner == old(owner);
}

instruction spend(budget: mut Budget, agent: signer, amount: u64) {
    require agent == budget.agent;
    require amount > 0;
    require amount <= budget.limit - budget.spent;
    budget.spent = budget.spent + amount;
    ensure budget.spent == old(budget.spent) + amount;
}
```

Delete the third `require` and Crust reports:

```
BROKEN      spend: always spent <= limit (budget: Budget)
            values: amount = 1
            before: budget.limit = 0, budget.spent = 0, ...
            after: budget.limit = 0, budget.spent = 1, ...
```

[`swap_pool.crust`](../examples/programs/swap_pool.crust) proves a harder rule:
no swap can lower the product of the pool's reserves.

[`escrow.crust`](../examples/programs/escrow.crust) holds real SOL: only the
buyer can release it, only the seller can refund it, and it always holds at least
what it promised to pay. [`token_escrow.crust`](../examples/programs/token_escrow.crust)
does the same job for tokens such as USDC.

[`launch_curve.crust`](../examples/programs/launch_curve.crust) is a token launchpad. It proves
that a curve always holds enough SOL to buy back every token it sold, and that fees can only go
to the wallets named at launch. It takes about a minute to prove. It does not check the mint, so
an app must check the authorities and the supply itself. The [launchpad](../examples/launchpad/README.md)
takes a `fixed mint` instead, and adds graduation.

## Rules

| Rule | Meaning |
| --- | --- |
| `ensure …;` in an instruction | True whenever that instruction succeeds |
| `always …;` in an account | True for every account of that type, from creation on |
| `once value per x;` in an instruction | No value is ever accepted twice for the same account, however many calls are made |
| `old(x.field)` | The value before the instruction |

`always` also has to survive things that happen without your program. Anyone can
send SOL to any account, so a rule like `always lamports == total` is reported as
broken. Write `always total <= available` instead.

Rules use whole numbers that never overflow, so `old(x.total) + amount` means
exactly that. A rule that divides needs a divisor that is provably above zero.
### Stop replays with `once`

Give each request a number, check it against a counter in the account, and move the
counter past it:

```
instruction rotate(vault: mut Vault, owner: signer, epoch: u64, root: key) {
    require owner == vault.owner;
    require epoch == vault.epoch;
    vault.root = root;
    vault.epoch = vault.epoch + 1;
    once epoch per vault;
}
```

Crust finds the counter itself. If you forget the second `require`, it shows you a
call that works twice. It also checks every other instruction: one that lowers the
counter or closes the account breaks the rule, because old numbers would work again.

- This way needs a `u64` that only goes up. Skipping ahead is fine. For random IDs, see below.
- It is counted for each account separately, for as long as that account exists.
- `once` doesn't check who is calling. Use a `signer` and a `require` for that.

Z3 proves what each single call does to the counter. A [Lean theorem](../lean/Once.lean)
covers any number of calls, for every program. You don't need Lean installed.

### IDs in any order with `mark`

Invoices, orders and claims often have random IDs. `mark` stops the instruction if
the ID was used before, and otherwise records it for good:

```
instruction pay(fund: mut Fund, owner: mut signer, to: mut wallet, invoice: key, amount: u64) {
    require owner == fund.owner;
    mark invoice per fund from owner;
    send amount from fund to to;
    once invoice per fund;
}
```

[`pay_once.crust`](../examples/programs/pay_once.crust) is the full file. The ID is a
`key` (32 bytes, such as a hash) or a `u64`.

- **Each ID costs 890,880 lamports**, about 0.0009 SOL. The signer named after `from`
  pays it, and it can't be recovered. There's no limit on how many IDs you use.
- **Check who is calling before you mark.** Otherwise a stranger can use up an ID first.
- IDs are separate for each instruction and each account.
- A mark outlives the account it is for, so closing and reopening the account doesn't
  make old IDs work again.
- Mark before a program account sends SOL. Each instruction can mark one ID.

Each used ID gets its own empty account. Crust adds that account, `invoice_mark` here,
and Solana's system program to the end of the account list. Its address comes from
the account, the instruction's 8-byte tag and the ID, and the IDL describes it.

**Only the rules you write are checked.** Crust cannot tell you about a rule you
forgot.

## Language

**Parameters**

| Written as | The account must be |
| --- | --- |
| `a: Budget` | A `Budget` owned by this program. Read only |
| `a: mut Budget` | The same, and writable |
| `a: new Budget` | An empty account of the right size, owned by this program, writable and signing. It is set up with every field zero |
| `a: signer` | A signing wallet with no data. Using its name gives its address |
| `a: mut signer` | The same, and it can send SOL |
| `a: mut wallet` | Any wallet with no data, to receive SOL. It does not sign |
| `a: tokens` | An SPL token account. Read only |
| `a: mut tokens of b` | A token account that belongs to `b` and can send and receive. `of b` works without `mut` too |
| `a: fixed mint` | An SPL mint whose supply can never grow: nobody can mint more or freeze a holder. Read only |
| `x: u64`, `x: key` | Not an account: a value sent with the instruction |

Every account must be different. Crust checks all of this for you.

**Statements:** `let`, assignment to a field, `if … else`, `send`, `close`, `mark`, and
`require`, which stops with an error when its condition is false. Nothing is saved when an
instruction fails.

**Expressions:** `+ - * / %`, comparisons, `&& || !`, `if`, `match`, your own `fn`
functions, and `muldiv(a, b, c)` for `a × b ÷ c` rounded down with a 128-bit
product. Arithmetic never wraps: overflow and division by zero stop the
instruction. `x.address` is an account's address.

**Moving SOL**

| Written as | What it does |
| --- | --- |
| `send x from a to b;` | Moves `x` lamports from a `mut signer`, or from an account of this program |
| `close a to b;` | Empties an account of this program, sends all its SOL to `b` and deletes it |
| `a.lamports` | Everything the account holds |
| `a.available` | What an account of this program can send |

A program account always keeps a small reserve, because Solana deletes accounts
that hold too little. The reserve is 6,960 lamports for each byte of data, plus
128 bytes. Solana's current minimum may be lower. `close` pays it back.

Write the checks that decide who may send. A `send` with no `require` lets anyone
take the money, and Crust objects only if one of your rules forbids it.

A wallet has to send before a program account does in the same instruction. When a
wallet sends, Crust adds Solana's system program to the end of the account list.

**Moving tokens**

`send x from a to b;` also moves tokens when `a` and `b` are `mut tokens`. The
amount is in the token's smallest unit. The sender must say whose tokens they are:

- **`of` a signer:** that wallet approves the transfer by signing.
- **`of` an account of this program:** the tokens sit in a vault that only your
  program can open. Crust derives the vault's owner from the account's address.

Token accounts have `.amount`, `.mint`, `.owner` and `.address`. Anyone can pass any
token account, so check the ones that matter, as in
`require vault.address == deal.vault;`. Send tokens before a program account sends
SOL or closes. Crust adds the accounts the transfer needs to the end of the list.

A `fixed mint` has `.address`, `.supply` and `.decimals`. Compare its address with a token account's `.mint`.

If you close an account while its vault still holds tokens, those tokens are stuck.

**Reading another program's accounts**

```
account Verdict from "<program address>" tagged "crustplv" {
    subject: key,
    epoch: u64,
}
```

An account declared this way belongs to the program you name, and starts with the 8 letters you give. You can only
read it, so it takes no `always` rules. Crust checks the owner, the tag and the size on every call. What the other
program writes there is up to that program: the proof says nothing about it, and it can change if that program is
upgraded.

**Errors**

| Code | Meaning |
| --- | --- |
| 1 | An account is wrong: owner, type, signature, not writable, or a different token |
| 2 | Arithmetic failed, or `trap` or `assert` stopped it |
| 3 | No instruction matches the accounts and data sent |
| 4 | Not enough SOL or tokens to send |
| 5 | This ID was already used |
| 6000 and up | Your `require` lines, numbered in file order. The IDL lists them |

[`launchpad.crust`](../examples/launchpad/launchpad.crust) uses all of this in one program: a bonding curve, a pool,
an agent's spending limit and a post-quantum check.

## Use it from an app

The [SDK](../sdk/README.md) makes instructions and reads accounts in Python and TypeScript, and runs
your program in a local Solana VM. For typed clients, or for Rust, generate them.

Accounts, instructions and errors follow Anchor's layout, so the IDL works with
Crust's client generator:

```sh
./crust idl-import build/agent_budget.idl.json --out-dir build/abi
./crust client-gen build/abi/abi.json --out-dir build/client
```

To create an account for a `new` parameter, call Solana's system program in the
same transaction with the program as owner. The size is 8 bytes plus 8 for each
`u64` and 32 for each `key`.

## What is proved

1. **The bytes.** The compiled program does what the source says: same result,
   same error, same account changes. This does not trust the compiler.
2. **The rules.** Each one holds after every successful run. An instruction that
   can never succeed is reported instead of counted as proved.

The [prover](program-proofs.md#how-it-works) and Z3 must be trusted. Compute
limits, the loader and the Solana runtime are not modelled. Payments go through
Solana's system program and the SPL Token program, which are assumed to move
exactly the amount asked. Solana can still refuse a transfer that would leave a
wallet with a tiny balance. `always` rules also assume that the program is not
upgraded to a different one. This is an automated check, not a security audit.

## Not supported yet

- A System Program account of any other size. Its size differs between clusters: 14 bytes on
  devnet and 21 on mainnet. Crust compiles and proves an instruction where a wallet sends SOL for
  both, or for one of them with `--network` (see [Networks](#networks)). If a cluster changes it
  to a third size, that instruction stops with error 3.
- Token-2022, wrapped SOL accounts, minting, and creating or closing token accounts.
- `always` rules about token balances. Use `ensure` for those.
- Calling other programs, your own derived addresses (apart from `mark`), clocks and logs.
- Lists, loops, and number types other than `u64`.
- Closing accounts or changing their size.
- Programs with very many branches in one instruction can take minutes to prove.
  Splitting an instruction helps, and `--jobs 4` proves four rules at a time.
