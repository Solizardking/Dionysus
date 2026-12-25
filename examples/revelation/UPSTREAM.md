# Draft, not sent: a question for the Metaplex agent team

**Title:** Could an agent's token come from a launch program other than Genesis?

`SetAgentTokenV1` in mpl-agent-identity (read at `a46fba6`) requires an account owned by the Genesis program and copies its
`base_mint` into `AgentIdentityV2.agent_token`. The field can be set once. An agent whose token launched anywhere else
cannot record it there.

We built a small example that uses the rest of the agent stack as it is. The agent's asset signer registers, launches a token
and controls a treasury through Core's `execute`, and control follows the NFT when it is sold. One command proves the program
and runs it beside your deployed Core and identity programs: `examples/revelation/check.sh`.

Three questions:

1. Is limiting `agent_token` to Genesis intended for good?
2. If not, would you consider a form where the asset signer names a mint, with a flag that tells readers it did not come from
   Genesis?
3. Would a stand-alone version of this example be useful in your docs or tests?

The example is experimental, unaudited and not deployed. We are not asking for an endorsement.
