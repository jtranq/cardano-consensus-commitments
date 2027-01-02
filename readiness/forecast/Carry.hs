{-# LANGUAGE BangPatterns #-}
{-# LANGUAGE DataKinds #-}
{-# LANGUAGE OverloadedStrings #-}

-- Diagnostic alternatives only. The release imports none of this module.
module Carry (carry, concatParents, packed) where

import Cardano.Crypto.Hash (hashToBytes, hashToBytesShort)
import Cardano.Ledger.BaseTypes.NonZero (unNonZero)
import Cardano.Ledger.Coin (unCoin, unCompactCoin)
import qualified Cardano.Ledger.Commitment as C
import Cardano.Ledger.Hashes (unVRFVerKeyHash)
import Cardano.Ledger.Keys (KeyHash (..), KeyRole (StakePool))
import Cardano.Ledger.State (IndividualPoolStake (..), PoolDistr (..))
import Data.Bits (shiftR)
import qualified Data.ByteString as B
import qualified Data.ByteString.Short as S
import qualified Data.Map.Strict as Map
import Data.Word (Word64, Word8)

type Leaf = Word64 -> KeyHash 'StakePool -> IndividualPoolStake -> C.Digest
type Parent = C.Digest -> C.Digest -> C.Digest

-- After n entries, one complete subtree per set bit, smallest first.
data Peaks = Empty | Peak !C.Digest !Peaks
data Prefix = Prefix !Word64 !Word64 !Peaks

foldPools :: Leaf -> Parent -> PoolDistr -> C.Digest
foldPools leaf parent pd =
  case Map.foldlWithKey' step (Prefix 0 0 Empty) (unPoolDistr pd) of
    Prefix n total peaks -> C.hashBytes $ B.concat
      ["\x12", C.u64 n, C.u64 total, C.u64 denominator, finish peaks]
 where
  denominator = fromInteger (unCoin (unNonZero (pdTotalActiveStake pd)))
  step (Prefix n subtotal peaks) pool info =
    Prefix (n+1) (subtotal + unCompactCoin (individualTotalPoolStake info))
           (push n (leaf n pool info) peaks)
  push !n !right rest
    | even n = Peak right rest
    | Peak left more <- rest = push (n `shiftR` 1) (parent left right) more
    | otherwise = error "missing complete subtree"
  finish Empty = B.empty
  finish (Peak right rest) = join right rest
  join !right Empty = right
  join !right (Peak left more) = join (parent left right) more
{-# INLINE foldPools #-}

ordinary :: Leaf
ordinary i (KeyHash pool) info = C.hashBytes $ B.concat
  [ "\x10", C.u64 i, hashToBytes pool, C.u64 (unCompactCoin (individualTotalPoolStake info))
  , hashToBytes (unVRFVerKeyHash (individualPoolStakeVrf info))
  ]

-- One fixed buffer for domain, ordinal, pool, amount and VRF hash.
compact :: Leaf
compact i (KeyHash pool) info = C.hashBytes (fst (B.unfoldrN 77 next 0))
 where
  !key = hashToBytesShort pool
  !vrf = hashToBytesShort (unVRFVerKeyHash (individualPoolStakeVrf info))
  !stake = unCompactCoin (individualTotalPoolStake info)
  byte :: Word64 -> Int -> Word8
  byte value pos = fromIntegral (value `shiftR` (8 * (7-pos)))
  next j = Just (at j, j+1)
  at 0 = 0x10
  at j
    | j < 9 = byte i (j-1)
    | j < 37 = S.index key (j-9)
    | j < 45 = byte stake (j-37)
    | otherwise = S.index vrf (j-45)

combine :: Parent
combine left right = C.hashBytes (B.concat ["\x11", left, right])

carry, concatParents, packed :: PoolDistr -> C.Digest
carry = foldPools ordinary (\left right -> C.hashBytes ("\x11" <> left <> right))
concatParents = foldPools ordinary combine
packed = foldPools compact combine
