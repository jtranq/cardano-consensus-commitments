{-# LANGUAGE CPP #-}
{-# LANGUAGE DataKinds #-}
{-# LANGUAGE OverloadedStrings #-}
{-# LANGUAGE TypeApplications #-}

module ZeroStake (checkZeroStake) where

import qualified Cardano.Crypto.Hash as Crypto
import Cardano.Ledger.BaseTypes (boundRational, mkActiveSlotCoeff)
import Cardano.Ledger.Coin (CompactForm (CompactCoin), knownNonZeroCoin, unCompactCoin)
import qualified Cardano.Ledger.Core as Core
import Cardano.Ledger.Keys (KeyHash (..))
import Cardano.Ledger.Shelley.LedgerState
  ( NewEpochState (..), esLState, esSnapshots, lsCertState )
import Cardano.Ledger.State
  ( PoolDistr (..), accountsMapL, calculatePoolDistr, certDStateL, certPStateL
  , dsAccounts, emptySnapShot, individualPoolStake, individualTotalPoolStake
  , instantStakeCredentialsL, snapShotFromInstantStake, ssStakeMarkPoolDistr )
import Cardano.Protocol.TPraos.BlockHeader (assertBoundedNatural, checkLeaderNatValue)
import Cardano.Slotting.Slot (EpochNo (..), SlotNo (..))
import Control.Monad (forM_, unless)
import qualified Data.ByteString as B
import Data.ByteString.Builder (Builder, byteString, toLazyByteString, word8, word64BE)
import qualified Data.ByteString.Lazy as L
import qualified Data.Map.Strict as Map
import Data.Maybe (isJust, isNothing)
import Data.Proxy (Proxy (..))
import Data.Word (Word32)
import Lens.Micro ((&), (.~), (^.))
import Ouroboros.Consensus.Cardano.Block (ConwayEra)
import qualified Ouroboros.Consensus.Shelley.Ledger.Commitment as C

type NES = NewEpochState ConwayEra

check :: String -> Bool -> IO ()
check label ok = unless ok (fail ("zero stake: " ++ label))

-- Build the preimages directly, without the candidate's accumulator or parent
-- encoder. The ledger denominator alone cannot distinguish zero from one lovelace.
reference :: Word32 -> SlotNo -> EpochNo -> PoolDistr -> B.ByteString
reference magic (SlotNo slot) (EpochNo epoch) pd =
  hash $
    word8 0 <> byteString "cardano-commitments/v1" <> word64BE (fromIntegral magic)
      <> word64BE slot <> word64BE epoch <> word8 1 <> byteString (hash (word8 128))
      <> word8 2 <> byteString stake
 where
  hash :: Builder -> B.ByteString
  hash = Crypto.digest (Proxy @Crypto.Blake2b_256) . L.toStrict . toLazyByteString
  entries = Map.toAscList (unPoolDistr pd)
  amount = unCompactCoin . individualTotalPoolStake
  leaf i (KeyHash key, pool) =
    hash (word8 4 <> word64BE i <> byteString (Crypto.hashToBytes key) <> word64BE (amount pool))
  pairs (a:b:xs) = hash (word8 5 <> byteString a <> byteString b) : pairs xs
  pairs rest = rest
  top [] = mempty
  top [digest] = byteString digest
  top xs = top (pairs xs)
  stake = hash $
    word8 6 <> word64BE (fromIntegral (length entries)) <> word64BE (sum (map (amount . snd) entries))
      <> top (zipWith leaf [0..] entries)

-- Keep the delegated accounts and registrations from genesis but vary the
-- instantaneous stake. A delegated credential can have a zero balance.
checkZeroStake :: Word32 -> NES -> IO ()
checkZeroStake magic genesis = do
  let cert = lsCertState (esLState (nesEs genesis))
      delegates = cert ^. certDStateL
      pools = cert ^. certPStateL
      distribution instant = calculatePoolDistr (snapShotFromInstantStake @ConwayEra instant delegates pools)
      empty = calculatePoolDistr emptySnapShot
      zero = distribution mempty
  (cred, _) <- maybe (fail "missing genesis accounts") pure $
    Map.lookupMin (dsAccounts delegates ^. accountsMapL)
  let one = distribution (mempty & instantStakeCredentialsL @ConwayEra .~ Map.singleton cred (CompactCoin 1))
      total = sum . map (unCompactCoin . individualTotalPoolStake) . Map.elems . unPoolDistr
  check "empty pool set" (Map.null (unPoolDistr empty))
  check "registered zero balances"
    (Map.size (unPoolDistr zero) == 20 && total zero == 0 && all ((== 0) . individualPoolStake) (unPoolDistr zero))
  check "one lovelace control" (Map.keysSet (unPoolDistr one) == Map.keysSet (unPoolDistr zero) && total one == 1)
  check "denominator" (all ((== knownNonZeroCoin @1) . pdTotalActiveStake) [empty, zero, one])

  -- Exercise the actual threshold predicate, separate from VRF signature
  -- validation and the required lookup of the issuer in the distribution.
  let smallest = assertBoundedNatural 256 0
  forM_ [1/20, 1/2, 1] $ \f -> do
    coeff <- maybe (fail "active slot coefficient") (pure . mkActiveSlotCoeff) (boundRational f)
    check "zero-weight threshold" (checkLeaderNatValue smallest 0 coeff == (f == 1))

  forM_ [empty, zero, one] $ \pd -> do
    transition magic genesis (nesPd genesis) pd
    transition magic genesis pd (nesPd genesis)
  putStrLn "Verified empty, all-zero and one-lovelace active distributions"

transition :: Word32 -> NES -> PoolDistr -> PoolDistr -> IO ()
transition magic genesis current future = do
  let es = nesEs genesis
      snapshots = (esSnapshots es) {ssStakeMarkPoolDistr = future}
      before = genesis {nesPd = current, nesEs = es {esSnapshots = snapshots}}
      epoch = nesEL before
      after = genesis {nesPd = future, nesEL = succ epoch}
      prime = C.prime magic before
      first = C.prepare before prime
      complete = C.prepare before first
      promote = C.promote epoch (succ epoch)
      verify :: SlotNo -> NES -> Maybe C.Cache -> IO ()
      verify slot state cached =
        let (root, _) = C.derive magic slot state Core.mkBasicBlockBody cached
        in check "unexpected root" $
             fmap Crypto.hashToBytes root == Just (reference magic slot (nesEL state) (nesPd state))
  check "cold prime" (isJust prime)
  check "promotion without preparation" (isNothing (promote prime))
#ifdef RESUME
  check "first preparation" (isJust (promote first))
#else
  check "first preparation" (isJust (promote first) == (Map.size (unPoolDistr future) <= 16))
#endif
  check "completed promotion" (isJust (promote complete))
  forM_ [Nothing, prime, first, complete] (verify (SlotNo 0) before)
  forM_ [Nothing, complete, promote first, promote complete, C.prime magic after] (verify (SlotNo 2400) after)
