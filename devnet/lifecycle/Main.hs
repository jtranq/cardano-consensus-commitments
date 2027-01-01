{-# LANGUAGE CPP #-}
{-# LANGUAGE DataKinds #-}
{-# LANGUAGE GADTs #-}
{-# LANGUAGE RankNTypes #-}
{-# LANGUAGE TypeApplications #-}

-- Replay the actual private forks through the candidate, including the ledger
-- tables. Equality of LedgerState alone deliberately ignores ShelleyStakeRoot.
module Main where

import Cardano.Binary (DecoderError)
import qualified Cardano.Ledger.Core as Core
import qualified Cardano.Ledger.Shelley.API as SL
import Cardano.Ledger.Shelley.LedgerState (NewEpochState (..), esSnapshots)
import Cardano.Ledger.State (ssStakeMarkPoolDistr, unPoolDistr)
import qualified Cardano.Protocol.Praos.BlockHeader as Praos
import Cardano.Slotting.Slot (EpochNo (..), SlotNo (..))
import Cardano.Tools.DBAnalyser.Block.Cardano (Args (CardanoBlockArgs))
import Cardano.Tools.DBAnalyser.HasAnalysis (mkProtocolInfo)
import Codec.CBOR.Decoding (Decoder, decodeBytes, decodeListLen)
import Codec.CBOR.Read (deserialiseFromBytes)
import Codec.CBOR.Write (toLazyByteString)
import Control.Monad (foldM, replicateM, unless)
import Control.Monad.Except (runExcept)
import qualified Data.ByteString.Lazy as L
import qualified Data.Map.Strict as Map
import Data.Maybe (isJust, isNothing)
import Data.SOP.Strict (NS (..))
import Data.Word (Word32)
import Ouroboros.Consensus.Block (blockHash, blockSlot)
import Ouroboros.Consensus.Cardano.Block
import Ouroboros.Consensus.Config (TopLevelConfig, configCodec, configLedger)
import qualified Ouroboros.Consensus.HardFork.Combinator.Basics as HF
import qualified Ouroboros.Consensus.HardFork.Combinator.Ledger as HF
import qualified Ouroboros.Consensus.HardFork.Combinator.State as HF
import Ouroboros.Consensus.Ledger.Abstract
import Ouroboros.Consensus.Ledger.Extended (ledgerState)
import Ouroboros.Consensus.Ledger.Tables.Utils
import Ouroboros.Consensus.Node.ProtocolInfo (ProtocolInfo (..))
import Ouroboros.Consensus.Shelley.Ledger.Block (shelleyBlockRaw)
import qualified Ouroboros.Consensus.Shelley.Ledger.Commitment as C
import qualified Ouroboros.Consensus.Shelley.Ledger.Ledger as S
import Ouroboros.Consensus.Shelley.Ledger.SupportsProtocol ()
import Ouroboros.Consensus.Storage.Serialisation (decodeDisk, encodeDisk)
import System.Environment (getArgs)
#ifdef ELECTIONS
import qualified Cardano.Crypto.Hash as Crypto
import Cardano.Ledger.BaseTypes (natVersion)
import Cardano.Ledger.Binary (decodeFull)
import Cardano.Ledger.State (PoolDistr)
import Codec.CBOR.Decoding (decodeWord64)
import qualified Control.Exception as Ex
import qualified Control.State.Transition.Extended as STS
import qualified Data.ByteString as B
import qualified Data.ByteString.Builder as Builder
import qualified Data.ByteString.Lazy.Char8 as Char8
import Data.Word (Word64)
import Cardano.Slotting.EpochInfo (epochInfoEpoch)
import qualified Ouroboros.Consensus.HardFork.History as History
import PraosOracle (checkPraos)
#endif
#ifdef ZERO_STAKE
import ZeroStake (checkZeroStake)
#endif
#ifdef RESUME
import Control.Exception (evaluate)
import Control.Monad (forM_, when)
import Data.Word (Word64)
import GHC.Clock (getMonotonicTimeNSec)
#endif

type Block = CardanoBlock StandardCrypto
type State = LedgerState Block ValuesMK
type Config = TopLevelConfig Block
type NES = NewEpochState ConwayEra
type Body = Core.BlockBody ConwayEra

magic :: Word32
#ifdef ELECTIONS
magic = 20261228
#else
magic = 20261224
#endif

check :: String -> Bool -> IO ()
check label ok = unless ok (fail label)

decode :: (forall s. Decoder s a) -> L.ByteString -> IO a
decode decoder bytes = do
  (rest, value) <- either (fail . show) pure (deserialiseFromBytes decoder bytes)
  check "trailing bytes" (L.null rest)
  pure value

load :: FilePath -> IO (Config, State)
load path = do
  info <- mkProtocolInfo (CardanoBlockArgs path Nothing)
  pure (pInfoConfig info, ledgerState (pInfoInitLedger info))

readBlocks :: Config -> FilePath -> IO [Block]
readBlocks cfg path = do
  raw <- L.readFile path >>= decode (decodeListLen >>= flip replicateM decodeBytes)
  let readOne bs = do
        let bytes = L.fromStrict bs
        finish <- decode (decodeDisk (configCodec cfg)) bytes
          :: IO (L.ByteString -> Either DecoderError Block)
        either (fail . show) pure (finish bytes)
  mapM readOne raw

view :: LedgerState Block mk -> (NES, Maybe C.Cache)
view (LedgerStateConway st) =
  (S.shelleyLedgerState st, S.shelleyStakeRoot (S.shelleyLedgerTransition st))
view _ = error "expected a Conway state"

ticked :: Config -> SlotNo -> State -> (NES, Maybe C.Cache)
ticked cfg slot st =
  case HF.tip (HF.tickedHardForkLedgerStatePerEra result) of
    S (S (S (S (S (S (Z (HF.FlipTickedLedgerState t))))))) ->
      (S.tickedShelleyLedgerState t, S.shelleyStakeRoot (S.tickedShelleyLedgerTransition t))
    _ -> error "expected a tick into Conway"
 where
  result = applyChainTick OmitLedgerEvents (configLedger cfg) slot (forgetLedgerTables st)

bodyOf :: Block -> (Body, Maybe C.Root)
bodyOf (BlockConway blk) =
  let SL.Block hdr body = shelleyBlockRaw blk
  in (body, Praos.hbCommitment (Praos.headerBody hdr))
bodyOf _ = error "unexpected era"

-- Never let two absent roots, or a permanently disabled cache, pass.
equivalent :: String -> SlotNo -> Body -> (NES, Maybe C.Cache) -> IO (Maybe C.Root)
equivalent label slot body (nes, cache) = do
  let derive = C.derive magic slot nes body
      fresh = fst (derive Nothing)
  check (label ++ ": stale root") (isJust fresh && fst (derive cache) == fresh)
  pure fresh

primed :: String -> SlotNo -> Body -> LedgerState Block mk -> IO (Maybe C.Root)
primed label slot body st = do
  check (label ++ ": missing cache") (isJust (snd (view st)))
  equivalent label slot body (view st)

restore :: Config -> State -> IO State
restore cfg st = do
  let codec = configCodec cfg
      bytes = toLazyByteString (encodeDisk codec (forgetLedgerTables st))
  recovered <- decode (decodeDisk codec) bytes :: IO (LedgerState Block EmptyMK)
  pure (ltwith recovered (ltprj st))

ready :: State -> Bool
ready state =
  let (nes, cache) = view state
      e = nesEL nes
  in isJust (C.promote e (succ e) cache)

advance :: Config -> State -> Block -> IO State
advance cfg before blk = do
  let slot = blockSlot blk
      label = show slot
      (body, signed) = bodyOf blk
      current = ticked cfg slot before
      ledger = configLedger cfg
  expected <- equivalent ("tick " ++ label) slot body current
  check ("signed header " ++ label) (expected == signed)
  applied <- either (fail . show) (pure . applyDiffs before) $
    runExcept (tickThenApply OmitLedgerEvents ledger blk before)
  let reapplied = applyDiffs before (tickThenReapply OmitLedgerEvents ledger blk before)
  a <- primed ("apply " ++ label) slot body applied
  b <- primed ("reapply " ++ label) slot body reapplied
  check ("reapply changed result " ++ label) (a == signed && b == a)
  -- Three pools fit in a single step on both branches. A fallback to fresh
  -- derivation must not hide a missing prepare or promote in the integration.
  check ("missing preparation " ++ label) (ready applied && ready reapplied)
  check ("missing active cache " ++ label) (isJust (snd current))
  pure applied

-- A 20-pool mark takes exactly two steps with the candidate's budget of 16.
-- Check the fast path and the fallback separately so disabling promotion fails.
preparation :: Body -> State -> IO ()
preparation body st = do
  let (nes, initial) = view st
      epoch = nesEL nes
      mark = ssStakeMarkPoolDistr (esSnapshots (nesEs nes))
      partial = C.prepare nes initial
      complete = C.prepare nes partial
      promote = C.promote epoch (succ epoch)
      next = nes {nesEL = succ epoch, nesPd = mark}
      skipped = nes {nesEL = succ (succ epoch)}
  check "expected 20 mark pools" (Map.size (unPoolDistr mark) == 20)
  check "genesis injection did not prime" (isJust initial)
#ifdef RESUME
  check "missing partial prefix" (fmap C.resumedPools (promote partial) == Just 16)
#else
  check "partial prefix promoted" (isNothing (promote partial))
#endif
  check "complete prefix discarded" (isJust (promote complete))
  check "skipped epoch promoted" (isNothing (C.promote epoch (succ (succ epoch)) complete))
  check "different source epoch promoted" (isNothing (C.promote (succ epoch) (succ (succ epoch)) complete))
  check "non-private cache" (isNothing (C.prime 1 nes))
  let test name state cached = do
        _ <- equivalent name (SlotNo 0) body (state, cached)
        pure ()
  test "prime" nes initial
  test "partial" nes partial
  test "complete" nes complete
  test "incomplete fallback" next (promote partial)
  test "prepared successor" next (promote complete)
  test "old epoch cache" next complete
  test "skipped epoch" skipped (C.promote epoch (succ (succ epoch)) complete)

main :: IO ()
main = do
  args <- getArgs
  case args of
#ifdef ELECTIONS
    ["--praos"] -> checkPraos
    ["--reject", path, chain] -> rejectionTest path chain
    ["--history", path, samples] -> historyTest path samples
    ["--elections", path, chain] -> electionTest path chain
    ["--activation", path, successor] -> do
      translationTest Core.mkBasicBlockBody path
      successorTest successor
#endif
#ifdef RESUME
    ["--boundary", path, chain, rounds] -> boundaryTest path chain (read rounds)
    ["--successor", path] -> successorTest path
#endif
    [config, shortPath, longPath, manyConfig, translationConfig] ->
      branches config shortPath longPath manyConfig translationConfig
    _ -> fail "expected two branches and their fixture configurations"

#ifdef ELECTIONS
-- A signed bad block must fail even when ledger rule validation is skipped.
-- Test the typed error before the hard fork wrapper drops the reason. Its
-- public reapply API assumes an already validated block on this very parent.
rejectionTest :: FilePath -> FilePath -> IO ()
rejectionTest config path = do
  (cfg, genesis) <- load config
  [blk] <- readBlocks cfg path
  recovered <- restore cfg genesis
  let slot = blockSlot blk
      (body, supplied) = bodyOf blk
      ledger = configLedger cfg
      exercise :: String -> State -> IO ()
      exercise label before = do
        check "missing initial forecast" (ready before)
        expected <- equivalent label slot body (ticked cfg slot before)
        check "negative control has correct commitment" (supplied /= expected)
        let tick = applyChainTick OmitLedgerEvents ledger slot (forgetLedgerTables before)
            input = applyDiffForKeys before (getBlockKeySets blk) tick
            verifyError :: CardanoLedgerError StandardCrypto -> IO ()
            verifyError (LedgerErrorConway (S.InvalidCommitment a b)) =
              check "wrong commitment error" (a == expected && b == supplied)
            verifyError other = fail ("unexpected ledger rejection " ++ show other)
        either verifyError (const (fail "applied invalid block")) $
          runExcept (tickThenApply OmitLedgerEvents ledger blk before)
        either verifyError (const (fail "ignored invalid root under ValidateNone")) $
          runExcept (applyBlockLedgerResultWithValidation STS.ValidateNone OmitLedgerEvents ledger blk input)
        let replayed = applyDiffs before (tickThenReapply OmitLedgerEvents ledger blk before)
        result <- Ex.try @Ex.ErrorCall (Ex.evaluate (ready replayed))
        case result of
          Left err -> check "unexpected reapply exception"
            (takeWhile (/= '\n') (Ex.displayException err) == "reapplyBlockLedgerResult: can't be from other era")
          Right _ -> fail "reapplied invalid block"
        putStrLn (unwords [label, "InvalidCommitment", render expected, render supplied])
  exercise "initial" genesis
  exercise "restored" recovered
 where
  render :: Maybe C.Root -> String
  render = maybe "missing" (Char8.unpack . Builder.toLazyByteString . Builder.byteStringHex . Crypto.hashToBytes)

-- Historical distribution pairs under the private activation domain. The
-- bodies come from mainnet and the surrounding ledger is a private fixture.
-- Neither a chain tick nor a ledger transition is being simulated here.
historyTest :: FilePath -> FilePath -> IO ()
historyTest path samples = do
  (cfg, genesis) <- load path
  blocks <- readBlocks cfg samples
  check "historical block count" (length blocks == 31)
  let template = fst (view genesis)
  (tables, claims) <- L.getContents >>= decode historyInput
  check "historical table count" (length tables == 32 && length claims == 31)
  let adjacent = zip tables (drop 1 tables)
      trials = zip3 [639..669] adjacent (zip claims blocks)
      changes = [e | (e, _, ((_, a, b), _)) <- trials, a /= b]
  check "unexpected early-key epochs" (changes == [646,647,649,650,655,656,668,669])
  let runSide pick claim =
        let step carried (e, ((a, badA), (b, badB)), ((s, target, altered), block)) = do
              let epoch = EpochNo e
                  slot = SlotNo s
                  current = pick a badA
                  forecast = pick b badB
                  expected = claim target altered
                  es = nesEs template
                  snapshots = (esSnapshots es) { ssStakeMarkPoolDistr = forecast }
                  state = template { nesEL = epoch, nesPd = current
                                   , nesEs = es { esSnapshots = snapshots } }
                  (body, signed) = bodyOf block
                  derive network = C.derive network slot state body
                  (cold, fresh) = derive magic Nothing
                  (warm, cached) = derive magic carried
                  promote = C.promote epoch (succ epoch)
                  label = "historical pair " ++ show e
              check (label ++ " sample") (blockSlot block == slot && isNothing signed)
              check (label ++ " digest") (fmap Crypto.hashToBytes cold == Just expected)
              check (label ++ " promotion") (warm == cold && (e == 639 || isJust carried))
              check (label ++ " cache") (isJust (promote fresh) && isJust (promote cached))
              check (label ++ " priming") (fst (derive magic (C.prime magic state)) == cold)
              check (label ++ " mainnet activation") (isNothing (fst (derive 764824073 Nothing)))
              pure (promote cached)
        in foldM step Nothing trials
  _ <- runSide const const
  _ <- runSide (flip const) (flip const)
  putStrLn "Verified 31 historical election pairs and eight premature-key differences"

historyInput :: Decoder s ([(PoolDistr, PoolDistr)], [(Word64, B.ByteString, B.ByteString)])
historyInput = do
  arity 2
  arity 32
  tables <- replicateM 32 $ do
    arity 2
    primary <- distribution
    replacement <- decodeBytes
    early <- if B.null replacement then pure primary else parse replacement
    pure (primary, early)
  arity 31
  claims <- replicateM 31 $ do
    arity 3
    (,,) <$> decodeWord64 <*> decodeBytes <*> decodeBytes
  pure (tables, claims)
 where
  arity n = decodeListLen >>= \m -> unless (n == m) (fail "historical input arity")
  parse raw = either (fail . show) pure (decodeFull (natVersion @10) (L.fromStrict raw))
  distribution = decodeBytes >>= parse

-- Restore the predecessor of every block, including both epoch boundaries.
-- The same signed root must survive both ordinary and recovered replay.
electionTest :: FilePath -> FilePath -> IO ()
electionTest config path = do
  (cfg, genesis) <- load config
  blocks <- readBlocks cfg path
  let epoch = nesEL . fst . view
      step before blk = do
        let slot = blockSlot blk
            (body, _) = bodyOf blk
            (nes, cached) = view before
            e = nesEL nes
        check "skipped epoch promoted" (isNothing (C.promote e (succ (succ e)) cached))
        check "wrong branch epoch promoted" (isNothing (C.promote (succ e) (succ (succ e)) cached))
        check "v1 magic activated" (isNothing (fst (C.derive 20261224 slot nes body cached)))
        recovered <- restore cfg before
        check "missing restored forecast" (ready recovered)
        normal <- advance cfg before blk
        replayed <- advance cfg recovered blk
        check "different epoch on replay" (epoch normal == epoch replayed)
        pure normal
  final <- foldM step genesis blocks
  check "missing transitions" (epoch genesis == EpochNo 0 && epoch final == EpochNo 2)
  -- Compare the normal path with a single tick to the very same slot.
  -- Never force an extension of the hard-fork history horizon. A tick alone
  -- is not a successful header, body or chain validation.
  case reverse blocks of
    [] -> fail "missing epoch-two probe"
    blk : _ -> do
      let slot = blockSlot blk
          (body, _) = bodyOf blk
          lookupEpoch :: State -> Either History.PastHorizonException EpochNo
          lookupEpoch st = runExcept $
            epochInfoEpoch (HF.epochInfoLedger (configLedger cfg)
              (HF.hardForkLedgerStatePerEra (forgetLedgerTables st))) slot
      check "sequential epoch outside history" (either (const False) (== epoch final) (lookupEpoch final))
      case lookupEpoch genesis of
        Left _ -> putStrLn ("Gap tick outside history horizon at " ++ show slot
                            ++ " sequential " ++ show (epoch final))
        Right target -> do
          let gap@(nes, cached) = ticked cfg slot genesis
              observed = nesEL nes
          check "gap ledger epoch differs from history" (target == epoch final && observed == target)
          check "gap retained cache" (isNothing cached)
          _ <- equivalent "gap tick" slot body gap
          putStrLn ("Gap tick at " ++ show slot ++ " direct " ++ show observed
                    ++ " sequential " ++ show (epoch final) ++ " cold cache")
  putStrLn ("Checked fresh and restored v2 derivations on " ++ show (length blocks) ++ " blocks")
#endif

branches :: FilePath -> FilePath -> FilePath -> FilePath -> FilePath -> IO ()
branches config shortPath longPath manyConfig translationConfig = do
  (cfg, genesis) <- load config
  short <- readBlocks cfg shortPath
  long <- readBlocks cfg longPath
  let shared = length (takeWhile id (zipWith (\a b -> blockHash a == blockHash b) short long))
  check "missing competing branches" (shared > 0 && shared < length short && length short < length long)
  let (probe, _) = bodyOf (head short)
      slot = SlotNo 0
      replay = foldM (advance cfg)
  _ <- primed "genesis injection" slot probe genesis
  ancestor <- replay genesis (take shared short)
  losing <- replay ancestor (drop shared short)
  _ <- primed "rollback" slot probe ancestor
  winning <- replay ancestor (drop shared long)
  let epoch = nesEL . fst . view
  check "rollback did not cross two epochs" (epoch ancestor == EpochNo 0 && epoch losing == EpochNo 2 && epoch winning == EpochNo 2)
  a <- primed "discarded branch" slot probe losing
  b <- primed "winning branch" slot probe winning
  check "branches have the same stake" (a /= b)
  -- Restoring the old distribution must also replace a same-epoch cache.
  let (old, _) = view losing
      (_, other) = view winning
  check "negative control did not detect stale cache" (fst (C.derive magic slot old probe other) /= a)
  case (losing, winning) of
    (LedgerStateConway st, LedgerStateConway otherSt) -> do
      let stale = st { S.shelleyLedgerTransition = S.shelleyLedgerTransition otherSt }
          repaired = S.primeShelleyStakeRoot magic stale
          cache = S.shelleyStakeRoot (S.shelleyLedgerTransition repaired)
      check "same-epoch cache not replaced" (isJust cache)
      _ <- equivalent "same-epoch injection" slot probe (old, cache)
      pure ()
    _ -> fail "forks did not finish in Conway"
  warm <- restore cfg winning
  d <- primed "restore winning stake" slot probe warm
  check "restore changed winning stake" (d == b)
  restored <- restore cfg ancestor
  check "snapshot retained a preparation" (not (ready restored || ready warm))
  _ <- primed "snapshot" slot probe restored
  replayed <- replay restored (drop shared long)
  c <- primed "snapshot replay" slot probe replayed
  check "snapshot changed winning branch" (c == b)
  (_, many) <- load manyConfig
  preparation probe many
#ifdef ZERO_STAKE
  checkZeroStake magic (fst (view many))
#endif
  translationTest probe translationConfig
  putStrLn ("Verified cache lifecycle on branches of " ++ show (length short, length long) ++ " blocks")

translationTest :: Body -> FilePath -> IO ()
translationTest probe translationConfig = do
  (beforeCfg, before) <- load translationConfig
  case before of
    LedgerStateBabbage st -> check "Babbage cache" (isNothing (S.shelleyStakeRoot (S.shelleyLedgerTransition st)))
    _ -> fail "translation test must start in Babbage"
  let boundary = SlotNo 2400
      translated = ticked beforeCfg boundary before
      -- Check the translation itself before the boundary tick can clear its cache.
      extended = HF.HardForkLedgerState $
        HF.extendToSlot (configLedger beforeCfg) boundary
          (HF.hardForkLedgerStatePerEra (forgetLedgerTables before))
  _ <- primed "Babbage to Conway" boundary probe extended
  _ <- equivalent "first Conway tick" boundary probe translated
  check "translation epoch" (nesEL (fst translated) == EpochNo 1)
#ifdef ELECTIONS
  let (nes, cached) = translated
      inactive network = isNothing (fst (C.derive network boundary nes probe cached))
  check "wrong network activation" (inactive 764824073 && inactive 20261224)
  check "post-translation forecast" (isJust (C.prime magic nes))
#endif

#ifdef RESUME
-- Keep the opaque call inside the timer. The caller alternates the order of
-- cold and warm work and varies the slot to avoid sharing a pure derivation.
{-# NOINLINE measured #-}
measured :: SlotNo -> NES -> Body -> Maybe C.Cache -> IO (C.Root, Word64)
measured slot state body cache = do
  begin <- getMonotonicTimeNSec
  root <- case fst (C.derive magic slot state body cache) of
    Nothing -> fail "missing private commitment"
    Just value -> evaluate value
  end <- getMonotonicTimeNSec
  pure (root, end - begin)

-- Decode the ledger at the actual ancestor, reattach its tables and replay
-- signed blocks. Only the commitment calculation is inside the timer.
boundaryTest :: FilePath -> FilePath -> Int -> IO ()
boundaryTest path chain rounds = do
  (cfg, genesis) <- load path
  blocks <- readBlocks cfg chain
  let (outgoing, successors) = span ((< SlotNo 500) . blockSlot) blocks
      history = length outgoing
      ledger = configLedger cfg
      apply st blk = do
        let slot = blockSlot blk
            (body, signed) = bodyOf blk
        root <- equivalent "snapshot replay" slot body (ticked cfg slot st)
        check "invalid signed root" (root == signed)
        a <- either (fail . show) (pure . applyDiffs st) $
          runExcept (tickThenApply OmitLedgerEvents ledger blk st)
        let b = applyDiffs st (tickThenReapply OmitLedgerEvents ledger blk st)
        ra <- primed "snapshot apply" slot body a
        rb <- primed "snapshot reapply" slot body b
        check "reapply changed signed root" (ra == root && rb == root)
        pure a
  check "insufficient history" (history > 180 && not (null successors))
  let crossing = head successors
      slot = blockSlot crossing
      (body, signed) = bodyOf crossing
  -- Keep a ledger version for each possible restore point without assuming
  -- that two states with the same epoch can share a cache.
  states <- foldM (\xs blk -> (:xs) <$> apply (head xs) blk) [genesis] outgoing
  let resume n = do
        restored <- restore cfg (states !! n)
        let (previous, initial) = view restored
            epoch = nesEL previous
        check "snapshot not primed" (isJust initial && isNothing (C.promote epoch (succ epoch) initial))
        ancestor <- foldM apply restored (drop (history - n) outgoing)
        let (before, cache) = view ancestor
            (after, carried) = ticked cfg slot ancestor
            count = maybe 0 C.resumedPools carried
            partial = n > 0 && n < 180
        check "wrong epoch boundary" (nesEL after == succ epoch && Map.size (unPoolDistr (nesPd after)) == 2875)
        check "wrong rotation" (nesPd after == ssStakeMarkPoolDistr (esSnapshots (nesEs before)))
        check "incorrect prefix length" (count == if partial then fromIntegral (n * 16) else 0)
        check "incorrect promotion" (isJust carried == (n > 0))
        check "skipped epoch resumed" (isNothing (C.promote epoch (succ (succ epoch)) cache))
        check "wrong epoch resumed" (isNothing (C.promote (succ epoch) (succ (succ epoch)) cache))
        check "carried an unfinished prefix twice" (isNothing (C.promote (succ epoch) (succ (succ epoch)) carried))
        adopted <- apply ancestor crossing
        _ <- restore cfg adopted >>= primed "successor restore" slot body
        -- Return to the pre-boundary state after adoption and tick again.
        let (again, resumed) = ticked cfg slot ancestor
        check "rollback lost prefix" (fmap C.resumedPools resumed == fmap C.resumedPools carried)
        _ <- equivalent "rollback across boundary" slot body (again, resumed)
        pure (n, count, after, carried)
  cases <- mapM resume [0,1,90,179,180]
  forM_ [0 .. rounds] $ \i -> do
    forM_ (if even i then cases else reverse cases) $ \(n, count, after, carried) -> do
      let cold = measured slot after body Nothing
          warm = measured slot after body carried
      ((a, x), (b, y)) <- if even i then (,) <$> cold <*> warm else flip (,) <$> warm <*> cold
      check "boundary root differs from signed root" (a == b && Just a == signed)
      when (i > 0) $ putStrLn $ unwords ["sample", show i, show n, show count, show x, show y]

#endif

#if defined(RESUME) || defined(ELECTIONS)
successorTest :: FilePath -> IO ()
successorTest path = do
  (cfg, genesis) <- load path
  let slot = SlotNo 2400
      ledger = configLedger cfg
      state = forgetLedgerTables genesis
      translated = HF.HardForkLedgerState $
        HF.extendToSlot ledger slot (HF.hardForkLedgerStatePerEra state)
  case translated of
    LedgerStateDijkstra st -> check "translation did not prime Dijkstra" $
      isJust (S.shelleyStakeRoot (S.shelleyLedgerTransition st))
    _ -> fail "expected Conway to Dijkstra translation"
  case HF.tip (HF.tickedHardForkLedgerStatePerEra (applyChainTick OmitLedgerEvents ledger slot state)) of
    S (S (S (S (S (S (S (Z (HF.FlipTickedLedgerState t)))))))) -> do
      let nes = S.tickedShelleyLedgerState t
          cache = S.shelleyStakeRoot (S.tickedShelleyLedgerTransition t)
          derive network = C.derive network slot nes Core.mkBasicBlockBody
          (fresh, installed) = derive magic Nothing
      check "first Dijkstra root" (isJust fresh && fst (derive magic cache) == fresh)
      check "disabled successor" (isNothing (fst (derive 20261225 installed)))
      check "Dijkstra restart" (fst (derive magic (C.prime magic nes)) == fresh)
      putStrLn "Verified private Conway to Dijkstra activation"
    _ -> fail "expected first Dijkstra tick"
#endif
