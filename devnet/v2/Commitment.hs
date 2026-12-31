{-# LANGUAGE DataKinds #-}
{-# LANGUAGE DeriveAnyClass #-}
{-# LANGUAGE DeriveGeneric #-}
{-# LANGUAGE OverloadedStrings #-}
{-# LANGUAGE ScopedTypeVariables #-}
{-# LANGUAGE TypeApplications #-}

-- | Research v2 replaces only the commitment module in the pinned private node.
module Ouroboros.Consensus.Shelley.Ledger.Commitment
  ( Cache, Root, derive, prepare, prime, promote
  ) where

import Cardano.Crypto.Hash (Hash, hashFromBytes, hashToBytes)
import Cardano.Ledger.BaseTypes.NonZero (unNonZero)
import Cardano.Ledger.Coin (unCoin, unCompactCoin)
import qualified Cardano.Ledger.Commitment as C
import qualified Cardano.Ledger.Commitment.Pair as Pair
import qualified Cardano.Ledger.Core as Core
import Cardano.Ledger.Hashes (HASH, extractHash, unVRFVerKeyHash)
import Cardano.Ledger.Keys (KeyHash (..))
import Cardano.Ledger.Shelley.LedgerState
  ( EpochState (esSnapshots), NewEpochState (nesEL, nesEs, nesPd) )
import Cardano.Ledger.State
  ( IndividualPoolStake (..), PoolDistr (..), SnapShots (ssStakeMarkPoolDistr) )
import Cardano.Ledger.TxIn (TxId (..))
import Cardano.Protocol.Praos.BlockHeader (CommitmentRoot)
import Cardano.Slotting.Slot (EpochNo (..), SlotNo (..))
import qualified Data.ByteString as B
import Data.Foldable (toList)
import qualified Data.Map.Strict as Map
import Data.Maybe (fromMaybe)
import Data.Proxy (Proxy (..))
import Data.Typeable (typeRep)
import Data.Word (Word32)
import GHC.Generics (Generic)
import Lens.Micro ((^.))
import NoThunks.Class (NoThunks)
import Ouroboros.Consensus.Shelley.Eras (ConwayEra, DijkstraEra, ShelleyBasedEra)

type Root = Hash HASH CommitmentRoot

-- The cache travels with the branch. Do not retain the pool map or snapshot.
data Cache = Complete !EpochNo !C.Digest !C.Digest | Promoted !EpochNo !C.Digest
  deriving (Show, Generic, NoThunks)

enabled :: forall era. ShelleyBasedEra era => Word32 -> Proxy era -> Bool
enabled magic era =
  magic == 20261228 &&
  (typeRep era == typeRep (Proxy @ConwayEra) || typeRep era == typeRep (Proxy @DijkstraEra))

distribution :: PoolDistr -> C.Digest
distribution pd = C.hashBytes $ B.concat
  [ "\x12", C.u64 (fromIntegral (Map.size pools)), C.u64 total, C.u64 denominator
  , reduce (zipWith leaf [0..] (Map.toAscList pools))
  ]
 where
  pools = unPoolDistr pd
  amount = unCompactCoin . individualTotalPoolStake
  total = Map.foldl' (\n p -> n + amount p) 0 pools
  denominator = fromInteger (unCoin (unNonZero (pdTotalActiveStake pd)))
  leaf i (KeyHash pool, info) = C.hashBytes $ B.concat
    [ "\x10", C.u64 i, hashToBytes pool, C.u64 (amount info)
    , hashToBytes (unVRFVerKeyHash (individualPoolStakeVrf info))
    ]
  reduce [] = B.empty
  reduce [root] = root
  reduce layer = reduce (pairs layer)
  pairs (l:r:rest) = C.hashBytes ("\x11" <> l <> r) : pairs rest
  pairs rest = rest

-- Only the next distribution on the same branch can be promoted. The new
-- mark is available after the tick, so compute it when a block needs it.
promote :: EpochNo -> EpochNo -> Maybe Cache -> Maybe Cache
promote previous current (Just (Complete source _ future))
  | source == previous, current > previous, current == succ previous =
      Just $! Promoted current future
promote _ _ _ = Nothing

roots :: NewEpochState era -> Maybe Cache -> (C.Digest, C.Digest)
roots state cached =
  case cached of
    Just (Complete e active next) | e == current -> (active, next)
    Just (Promoted e active) | e == current -> (active, future)
    _ -> (distribution (nesPd state), future)
 where
  current = nesEL state
  future = distribution (ssStakeMarkPoolDistr (esSnapshots (nesEs state)))

prime :: forall era. ShelleyBasedEra era => Word32 -> NewEpochState era -> Maybe Cache
prime magic state
  | enabled magic (Proxy @era) = Just $! uncurry (Complete (nesEL state)) (roots state Nothing)
  | otherwise = Nothing

-- Both roots are mandatory from the first block. There is no background prefix.
prepare :: NewEpochState era -> Maybe Cache -> Maybe Cache
prepare _ = id

derive ::
  forall era. ShelleyBasedEra era =>
  Word32 -> SlotNo -> NewEpochState era -> Core.BlockBody era ->
  Maybe Cache -> (Maybe Root, Maybe Cache)
derive magic (SlotNo slot) state body cached
  | not (enabled magic (Proxy @era)) = (Nothing, Nothing)
  | otherwise = (Just root, Just $! cache)
 where
  (active, future) = roots state cached
  cache = Complete (nesEL state) active future
  txs = map (hashToBytes . extractHash . unTxId . Core.txIdTx) (toList (body ^. Core.txSeqBlockBodyL))
  tx = Pair.transactionRoot txs
  EpochNo epoch = nesEL state
  consensus = C.hashBytes $ B.concat
    ["\x13", C.u64 epoch, "\x00", active, "\x01", future]
  digest = C.hashBytes $ B.concat
    [ "\0cardano-commitments/v2", C.u64 (fromIntegral magic), C.u64 slot, C.u64 epoch
    , "\x01", tx, "\x02", consensus
    ]
  root = fromMaybe (error "BLAKE2b-256 digest width") (hashFromBytes digest)
