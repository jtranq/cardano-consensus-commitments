{-# LANGUAGE BangPatterns #-}
{-# LANGUAGE DataKinds #-}
{-# LANGUAGE TypeApplications #-}
{-# OPTIONS_GHC -fno-full-laziness -fno-cse #-}
module Main where

import Cardano.Ledger.BaseTypes (natVersion)
import Cardano.Ledger.Binary (decodeFull)
import Cardano.Ledger.State (PoolDistr)
import Control.DeepSeq (force)
import Control.Exception (evaluate)
import Control.Monad (forM_, replicateM, unless)
import qualified Data.Binary.Get as G
import qualified Data.Binary.Put as P
import qualified Data.ByteString as B
import qualified Data.ByteString.Lazy as L
import Data.Word (Word32, Word64)
import GHC.Clock (getMonotonicTimeNSec)
import GHC.Conc (getAllocationCounter)
import GHC.Stats (getRTSStats, getRTSStatsEnabled, gcs, major_gcs, gc_elapsed_ns)
import System.Mem (performMajorGC)
import qualified Carry
import qualified Reference

type Table = (PoolDistr, B.ByteString)
type Method = PoolDistr -> B.ByteString

methods :: [Method]
methods = [Reference.distribution, Reference.concatOnly, Carry.carry, Carry.concatParents, Carry.packed]

input :: G.Get ([Table], [(Word32, Word32)])
input = do
  count <- G.getWord32be
  tables <- replicateM (fromIntegral count) $ do
    expected <- G.getByteString 32
    raw <- G.getWord32be >>= G.getLazyByteString . fromIntegral
    pd <- either (fail . show) pure (decodeFull (natVersion @10) raw)
    pure (pd, expected)
  size <- G.getWord32be
  order <- replicateM (fromIntegral size) $ (,) <$> G.getWord32be <*> G.getWord32be
  done <- G.isEmpty
  unless done (fail "trailing input")
  pure (tables, order)

-- Time a fresh invocation on a fully evaluated map. Keep lookup, verification
-- and output outside the interval. Allocation is local to the calling thread.
timed :: Method -> PoolDistr -> IO (B.ByteString, Word64, Word64, Word32, Word32, Word64)
timed method pd = do
  s <- getRTSStats
  before <- getAllocationCounter
  start <- getMonotonicTimeNSec
  !root <- evaluate (force (method pd))
  stop <- getMonotonicTimeNSec
  after <- getAllocationCounter
  t <- getRTSStats
  unless (stop > start && before > after && gc_elapsed_ns t >= gc_elapsed_ns s) $
    fail "missing clock or allocation"
  pure (root, stop-start, fromIntegral (before-after), gcs t - gcs s,
        major_gcs t - major_gcs s, fromIntegral (gc_elapsed_ns t - gc_elapsed_ns s))
{-# NOINLINE timed #-}

main :: IO ()
main = do
  enabled <- getRTSStatsEnabled
  unless enabled (fail "requires RTS statistics")
  raw <- L.getContents
  (tables, order) <- evaluate $ force (G.runGet input raw)
  -- Untimed warmup also checks every synthetic and altered map.
  forM_ tables $ \(pd, expected) ->
    forM_ methods $ \method ->
      unless (method pd == expected) (fail "forecast preflight mismatch")
  performMajorGC
  forM_ order $ \(index, arm) -> do
    let !(pd, expected) = tables !! fromIntegral index
        !method = methods !! fromIntegral arm
    (root, elapsed, bytes, collections, major, gcTime) <- timed method pd
    unless (root == expected) (fail "measured forecast mismatch")
    L.putStr $ P.runPut $ do
      P.putWord32be index
      P.putWord32be arm
      P.putWord64be elapsed
      P.putWord64be bytes
      P.putWord32be collections
      P.putWord32be major
      P.putWord64be gcTime
      P.putByteString root
