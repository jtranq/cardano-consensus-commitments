-- Time the pinned library on the private testnet's public inputs. Decode
-- and force the entire workload before starting any of the per-call timers.
{-# LANGUAGE BangPatterns #-}
module Main where

import qualified Cardano.Ledger.Commitment as C
import qualified Cardano.Ledger.Commitment.Pair as Pair
import Control.DeepSeq (force)
import Control.Exception (evaluate)
import Control.Monad (replicateM, unless)
import Data.Binary.Get
import qualified Data.ByteString as B
import qualified Data.ByteString.Lazy as L
import qualified Data.ByteString.Short as S
import Data.List (foldl')
import Data.Word (Word64)
import GHC.Clock (getMonotonicTimeNSec)

type Pool = (S.ShortByteString, Word64)
type Block = (Word64, [B.ByteString])
type Epoch = (Word64, Word64, [Pool], [Block])

items :: Get a -> Get [a]
items readOne = getWord32be >>= flip replicateM readOne . fromIntegral

readEpoch :: Get Epoch
readEpoch = do
  epoch <- getWord64be
  total <- getWord64be
  pools <- items ((,) <$> (S.toShort <$> getByteString 28) <*> getWord64be)
  blocks <- items ((,) <$> getWord64be <*> items (getByteString 32))
  pure (epoch, total, pools, blocks)

-- PoolAccumulator and strict ByteString force the hash work at WHNF.
timed :: a -> IO (Word64, a)
timed value = do
  start <- getMonotonicTimeNSec
  result <- evaluate value
  end <- getMonotonicTimeNSec
  pure (end - start, result)
{-# NOINLINE timed #-}

-- Exercise the same 16-pool fold as Commitment.prepare. The last batch
-- includes finalization. No ledger map traversal or snapshot lookup here.
batches :: Word64 -> C.PoolAccumulator -> [Pool] -> IO ([Word64], C.Digest)
batches total acc pools = do
  let (batch, rest) = splitAt 16 pools
      prefix = foldl' (uncurry . C.addPoolShort) acc batch
  if null rest then do
    (ns, root) <- timed $ case C.finishPools total prefix of
      Just digest -> digest
      Nothing -> error "inconsistent weights"
    pure ([ns], root)
  else do
    (ns, next) <- timed prefix
    (times, root) <- batches total next rest
    pure (ns : times, root)

runEpoch :: Word64 -> Epoch -> IO B.ByteString
runEpoch magic (epoch, total, pools, blocks) = do
  (times, stake) <- batches total C.startPools pools
  let one (slot, ids) = do
        let !context = C.Context magic slot epoch
        (ns, root) <- timed $ Pair.combine context (Pair.transactionRoot ids) stake
        pure (C.u64 ns <> root)
  outputs <- mapM one blocks
  pure (B.concat (map C.u64 times ++ [stake] ++ outputs))

main :: IO ()
main = do
  input <- L.getContents
  let readTrace = do
        magic <- getWord64be
        epochs <- items readEpoch
        done <- isEmpty
        unless done (fail "trailing data")
        pure (magic, epochs)
  (magic, epochs) <- evaluate $ force (runGet readTrace input)
  B.putStr . B.concat =<< mapM (runEpoch magic) epochs
